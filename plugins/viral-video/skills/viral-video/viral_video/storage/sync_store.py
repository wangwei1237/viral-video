"""Project-local audio-sync slice resolution, voice profile loading, and master soundtrack verification."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from viral_video.domain import sync as av
from viral_video.storage.registry import read, sha


def resolve_slice(ep: Path, name: str) -> Path:
    for root in (ep, ep.parent):
        path = root / name
        if path.is_file():
            return path.resolve()
    raise ValueError(f"Missing audio_sync: {name}")


def load_voice_profile(project: Path, shot: Mapping[str, Any]) -> dict[str, Any]:
    sync_cfg = shot.get("sync") or {}
    speaker_raw = sync_cfg.get("speaker_id")
    if not speaker_raw:
        return {}
    speaker = av.validate_speaker_id(speaker_raw)
    folder = project / "cast" / speaker / "voice"
    raw_profile = read(folder / "voice_profile.json")
    if raw_profile is None:
        raise FileNotFoundError(folder / "voice_profile.json")
    profile = av.validate_voice_profile(
        raw_profile,
        speaker,
        characters=shot.get("characters") or (),
        visible_mouth=bool(sync_cfg.get("visible_mouth", True)),
    )
    ref = (folder / profile["reference_audio"]).resolve()
    if not ref.is_relative_to(folder.resolve()) or not ref.is_file():
        raise ValueError(f"{speaker}: missing local voice reference")
    return profile


def verify_sync_plan(
    ep: Path,
    shots: Sequence[Mapping[str, Any]],
    mix: Mapping[str, Any],
    crossfade: float | None = None,
) -> dict[str, dict[str, int]]:
    """Reject changed master soundtracks, slices, or frame clocks before a paid request or mix."""
    bound = [s for s in shots if s.get("audio_sync")]
    if not bound:
        return {}
    source = Path(mix.get("bgm") or "")
    if mix.get("replace_clip_audio") is not True or not source.is_file() or mix.get("trim_to_duration") is False:
        raise ValueError("audio_sync requires a local master bgm, replace_clip_audio and duration trimming")
    if mix.get("bgm_loop") or not float(mix.get("bgm_gain", 1)) > 0:
        raise ValueError("Sync master must be audible and non-looping")
    source_hash = sha(source)
    timeline: dict[str, dict[str, int]] = {}
    for shot in bound:
        sid = str(shot["id"])
        path = resolve_slice(ep, str(shot["audio_sync"]))
        plan_file = path.parent / "sync_plan.json"
        if not plan_file.is_file():
            raise ValueError(f"{sid}: missing sync_plan.json, run media slice-audio")
        plan = read(plan_file, {})
        fade = float(plan["crossfade"])
        expected = av.clock(shots, fade)
        if timeline and timeline != expected:
            raise ValueError(f"{sid}: sync timeline changed, re-slice before stitching")
        av.validate_sync_plan_entry(
            sid,
            float(shot["duration"]),
            expected,
            plan,
            source_sha256=source_hash,
            slice_sha256=sha(path),
            bgm_start_s=float(mix.get("bgm_start_s", 0)),
            bgm_end_s=mix.get("bgm_end_s"),
            crossfade=crossfade,
        )
        timeline = expected
    return timeline
