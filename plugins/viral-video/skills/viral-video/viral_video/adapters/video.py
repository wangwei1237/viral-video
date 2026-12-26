"""Video modality adapter: multi-voice slot fitting, decode verification, and atomic collection.

Sub-tier 3.1 branch rules:
- Zero imports from sibling modality adapters (`multimodal`, `review`).
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from viral_video.adapters.models.catalog import ModelProfile
from viral_video.adapters.providers.registry import get_provider
from viral_video.probing.media import probe_duration, verify_video_decode

_REMOTE_PREFIXES = ("https://", "http://", "asset://", "data:")


def _audio_duration_s(ref: str) -> float | None:
    if ref.startswith(_REMOTE_PREFIXES):
        return None
    dur = probe_duration(ref)
    return dur if dur > 0 else None


def fit_voices(
    ep_dir: Path,
    shot_id: str,
    entries: list[tuple[str, str]],
    *,
    max_total_s: float = 14.0,
) -> list[str]:
    """Trim local multi-voice references under media-embedded voice total duration caps."""
    if len(entries) <= 1:
        return [ref for _, ref in entries]
    durations = [_audio_duration_s(ref) for _, ref in entries]
    known_total = sum(d for d in durations if d is not None)
    if known_total <= max_total_s:
        return [ref for _, ref in entries]

    per_ref_s = max_total_s / len(entries)
    out_dir = ep_dir / "voice-refs" / shot_id
    out_dir.mkdir(parents=True, exist_ok=True)
    fitted: list[str] = []
    for (char, ref), duration in zip(entries, durations):
        if ref.startswith(_REMOTE_PREFIXES) or duration is None or duration <= per_ref_s:
            fitted.append(ref)
            continue
        out = out_dir / f"{char}.mp3"
        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                ref,
                "-t",
                f"{per_ref_s:.3f}",
                "-ac",
                "1",
                "-ar",
                "24000",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "128k",
                str(out),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        fitted.append(str(out))
    return fitted


def prepare_voices(
    profile: ModelProfile,
    ep: Path,
    sid: str,
    entries: list[tuple[str, str]],
    audios: list[str],
    media: list[str],
) -> str | None:
    refs = list(dict.fromkeys([r for _, r in entries] + audios))
    if not refs:
        return None
    if len(refs) > 1 and "multi_voice" not in profile.features:
        raise ValueError("Model lacks multi_voice")
    if profile.voice_mode == "media":
        media.extend(fit_voices(ep, sid, entries))
        media.extend(x for x in audios if x not in media)
        return None
    media.extend(x for x in refs[1:] if x not in media)
    return refs[0]


def render_clip(profile: ModelProfile, **params: Any) -> dict[str, Any]:
    out = Path(params["out_path"])
    result = get_provider(profile.provider).render_video(profile, **params)
    if profile.provider == "command":
        verify_video_decode(out, video_only=True)
    return result


def collect_clip(
    profile: ModelProfile,
    remote_id: str,
    dest: Path,
    details: dict[str, Any],
) -> None:
    """Collect an already-submitted remote video task atomically into dest without re-submitting."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "clip.mp4"
        get_provider(profile.provider).collect_video(profile, remote_id, out, details)
        verify_video_decode(out, video_only=True)
        os.link(out, dest)
