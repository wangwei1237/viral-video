"""Compile the complete shot batch and freeze model/adapter identity before reserving budget."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from viral_video import adapters
from viral_video.core.version import VERSION
from viral_video.creation import assets as a
from viral_video.creation.prompts import prepare
from viral_video.storage.registry import sha


def compile_batch(
    ep: Path,
    sb: dict[str, Any],
    plan: dict[str, Any],
    rows: dict[str, dict[str, Any]],
    targets: list[str],
    spec: dict[str, Any],
    *, with_review: bool = False,
) -> dict[str, dict[str, Any]]:
    if not targets:
        return {}
    if with_review:
        review_svc, explicit_review_model = adapters.service_spec("review")
        review_meta = adapters.prepare_review(review_svc, explicit_model=explicit_review_model)
    else:
        review_svc = "agent"
        review_meta = dict(review_model_id=None, review_adapter_revision=None)
    scenes = {s["id"]: s for s in sb["scenes"]}
    shots = {s["id"]: s for s in sb["shots"]}
    panels = a._build_animatic_index(ep)
    indexes = (scenes, a._build_cast_index(ep), a._build_set_index(ep), a._build_prop_index(ep), panels)
    voices = a._build_cast_voice_index(ep)
    plans: dict[str, dict[str, Any]] = {}

    for sid in targets:
        row = rows[sid]
        kind = row["kind"]
        shot = SimpleNamespace(**{**dict(characters=[], props=[], set_id=None), **shots[sid], "kind": kind})
        media = a._resolve_media(shot, *indexes)
        if kind != "r2v":
            media = media[:1] if kind == "i2v" else []
        entries = a._resolve_voice_media_entries(shot, voices)
        needs = set(plan.get("requirements", {}).get(sid, []))
        if getattr(shot, "negative_prompt", None):
            needs.add("negative_prompt")
        prev = row.get("predecessor")
        if prev:
            needs.add("first_frame")
        if "first_frame" in needs and (not prev or kind == "t2v"):
            raise ValueError("Required first frame needs a valid predecessor and image-capable kind")

        audios: list[str] = []
        for key, items in (("ref_videos", media), ("ref_audios", audios)):
            for raw in shots[sid].get(key, []) or []:
                ref = a._resolve_shot_extra_ref(ep, raw)
                if not ref:
                    raise ValueError("Missing reference: " + raw)
                items.append(ref)
                if key == "ref_videos":
                    needs.add("video_ref")
                    if not a._is_remote_media_ref(ref):
                        needs.add("local_video")

        refs = set(audios + [r for _, r in entries])
        if refs:
            if kind != "r2v":
                raise ValueError("Explicit voice references require r2v")
            needs.add("audio_ref")
        if len(refs) > 1:
            needs.add("multi_voice")
        if any(a._is_remote_media_ref(r) for r in media + list(refs)):
            needs.add("remote")

        opts = dict(duration=shot.duration, kind=kind, ratio=spec["ratio"], resolution=spec["resolution"])
        provider = adapters.resolve("video", row["model"], features=needs, **opts)
        item: dict[str, Any] = dict(
            id=sid,
            provider=provider,
            review=review_svc,
            features=sorted(needs),
            input=row["input"],
            predecessor=prev,
            media=media,
            entries=entries,
            audios=audios,
            characters=shot.characters,
            prompt=a._with_storyboard_reference_note(shot.prompt, kind == "r2v" and sid in panels),
            seed=getattr(shot, "seed", None),
            negative_prompt=getattr(shot, "negative_prompt", None),
            **opts,
        )
        item.update(adapters.prepare(provider, kind))
        item.update(review_meta)
        item["template_revision"] = VERSION
        item["media_sha256"] = {r: sha(r) for r in [*media, *refs] if not a._is_remote_media_ref(r)}
        item["prompt"] = prepare(ep, item, item["voice_mode"])
        plans[sid] = item
    return plans


def summary(plans: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    fields = (
        "id provider model_id adapter_revision review review_model_id with_review "
        "attempt_number features input predecessor duration kind ratio resolution"
    ).split()
    return [{k: item[k] for k in fields} for item in plans.values()]


def estimate(plans: dict[str, dict[str, Any]], sb: dict[str, Any], cap: int) -> dict[str, Any]:
    groups: list[int] = []
    kinds: dict[str, dict[str, int]] = {}
    for item in plans.values():
        if not item["predecessor"]:
            groups.append(0)
        groups[-1] += item["duration"]
        stats = kinds.setdefault(item["kind"], dict(shots=0, seconds=0))
        stats["shots"] += 1
        stats["seconds"] += item["duration"]
    lanes = [0] * min(cap, max(1, len(groups)))
    for duration in groups:
        lanes[lanes.index(min(lanes))] += duration
    out: dict[str, Any] = dict(
        shots=len(plans),
        total_clip_seconds=sum(groups),
        parallel_groups=len(groups),
        duration_by_kind=kinds,
        concurrency_cap=cap,
        estimated_render_seconds_serial=int(sum(groups) * 1.5),
        estimated_render_seconds_parallel=int(max(groups, default=0) * 1.5),
        estimated_render_seconds_with_concurrency_cap=int(max(lanes) * 1.5),
    )
    if sb.get("mode") == "narration":
        out["tts"] = dict(estimated_chars=sum(len(s.get("narration_text") or "") for s in sb["shots"]))
    return out
