"""Pure frame-quantized sync clock and specification invariants (Tier 4 domain leaf: zero file I/O)."""
from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence

FPS = 30
FEATURES: dict[str, str] = {
    "dialogue": "lip_sync",
    "singing": "singing_sync",
    "beat": "beat_sync",
    "instrument": "instrument_sync",
}
ASSESSMENT_FIELDS: tuple[str, ...] = ("timing", "mouth", "identity", "accent", "delivery")


def clock(shots: Sequence[Mapping[str, Any]], crossfade: float) -> dict[str, dict[str, int]]:
    overlap = round(crossfade * FPS)
    if overlap < 0 or not math.isclose(overlap / FPS, crossfade, abs_tol=1e-6):
        raise ValueError("Sync crossfade must be a nonnegative whole number of frames at 30 fps")
    cursor = 0
    result: dict[str, dict[str, int]] = {}
    for shot in shots:
        sid = str(shot["id"])
        frames = round(float(shot["duration"]) * FPS)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", sid) or sid in result or frames <= overlap:
            raise ValueError(f"Invalid sync shot or overlap: {sid}")
        result[sid] = dict(start_frame=cursor, end_frame=cursor + frames)
        cursor += frames - overlap
    return result


def validate_spec(spec: Any, sid: str, audio: str | None) -> None:
    if not isinstance(spec, dict):
        raise ValueError(f"{sid}: invalid sync object")
    if not spec:
        return
    for field in ("visible_mouth", "attach_voice_reference"):
        if field in spec and not isinstance(spec[field], bool):
            raise ValueError(f"{sid}: {field} must be boolean")
    primary = spec.get("primary")
    secondary = spec.get("secondary", [])
    if (
        primary not in (*FEATURES, "ambient", "narration")
        or not isinstance(secondary, list)
        or any(k not in FEATURES for k in secondary)
        or spec.get("precision", "strict") not in ("strict", "reference")
    ):
        raise ValueError(f"{sid}: invalid sync type or precision")
    if (primary in FEATURES or secondary) and not audio:
        raise ValueError(f"{sid}: missing audio_sync")
    if any(k in ("dialogue", "singing") for k in [primary, *secondary]) and not re.fullmatch(
        r"[\w-]+", str(spec.get("speaker_id") or "")
    ):
        raise ValueError(f"{sid}: supply speaker_id")


def check_clock(expected: Mapping[str, Mapping[str, int]], actual: Sequence[Mapping[str, Any]]) -> None:
    if not expected:
        return
    if list(expected) != [s["shot"] for s in actual]:
        raise ValueError("Sync shot order changed")
    for row in actual:
        for edge in ("start", "end"):
            if abs(float(row[edge]) * FPS - expected[row["shot"]][edge + "_frame"]) > 1.0001:
                raise ValueError(f"Sync {edge} drift exceeds one frame: {row['shot']}")


def validate_speaker_id(speaker: Any) -> str:
    if not isinstance(speaker, str) or not re.fullmatch(r"[\w-]+", speaker):
        raise ValueError("Invalid speaker_id")
    return speaker


def validate_voice_profile(
    profile: Any,
    speaker: str,
    *,
    characters: Sequence[str] = (),
    visible_mouth: bool = True,
) -> dict[str, Any]:
    if not isinstance(profile, Mapping) or profile.get("character_id") != speaker or any(
        not isinstance(profile.get(k), str) or not str(profile[k]).strip()
        for k in ("voice_id", "language", "accent", "reference_audio", "delivery")
    ):
        raise ValueError(f"{speaker}: incomplete voice profile")
    if characters and speaker not in characters and visible_mouth:
        raise ValueError(f"{speaker}: speaker not in shot")
    return dict(profile)


def validate_sync_plan_entry(
    sid: str,
    duration: float,
    expected_clock: Mapping[str, Mapping[str, int]],
    plan: Mapping[str, Any],
    *,
    source_sha256: str,
    slice_sha256: str,
    bgm_start_s: float,
    bgm_end_s: Any,
    crossfade: float | None = None,
) -> None:
    fade = float(plan["crossfade"])
    if plan.get("clock") != expected_clock or (crossfade is not None and not math.isclose(crossfade, fade)):
        raise ValueError(f"{sid}: sync timeline changed, re-slice before stitching")
    item = next((x for x in (plan.get("slices") or ()) if x.get("shot") == sid), None)
    if (
        not item
        or abs(float(item["duration"]) - float(duration)) > 1 / FPS
        or item.get("slice_sha256") != slice_sha256
        or source_sha256 != plan.get("source_sha256")
    ):
        raise ValueError(f"{sid}: changed audio source or slice")
    if (
        bgm_start_s != plan.get("start_offset_s")
        or bgm_end_s != plan.get("stop_timeline_s")
        or abs(float(item["source_start"]) - bgm_start_s - expected_clock[sid]["start_frame"] / FPS) > 0.001
    ):
        raise ValueError(f"{sid}: master audio offset or stop changed")


def validate_sync_assessment(
    sid: str,
    shot_sync: Any,
    report_data: Mapping[str, Any],
    assessment_data: Mapping[str, Any] | None,
    *,
    video_sha256: str,
    preview_sha256: str,
    slice_sha256: str,
) -> list[str]:
    if (
        report_data.get("video_sha256") != video_sha256
        or report_data.get("preview_sha256") != preview_sha256
        or report_data.get("slice_sha256") != slice_sha256
    ):
        return [f"{sid}: stale sync preview"]
    if report_data.get("sync") != shot_sync or report_data.get("shot") != sid:
        return [f"{sid}: changed sync requirements"]
    if assessment_data is None:
        return [f"{sid}: missing Agent sync assessment"]
    if assessment_data.get("preview_sha256") != report_data.get("preview_sha256") or assessment_data.get("verdict") != "PASS":
        return [f"{sid}: outdated or unresolved sync assessment"]
    fields = list(ASSESSMENT_FIELDS)
    answers = [assessment_data.get(k) for k in fields]
    if any(not isinstance(x, str) or len(x.strip()) < 6 for x in answers) or len({str(x).strip() for x in answers}) != len(fields):
        return [f"{sid}: provide distinct observations for {fields}"]
    return []
