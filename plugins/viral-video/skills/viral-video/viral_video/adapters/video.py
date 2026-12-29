"""Video modality adapter: ordered voice references, decode verification, and atomic collection.

Sub-tier 3.1 branch rules:
- Zero imports from sibling modality adapters (`multimodal`, `review`).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from viral_video.adapters.models.catalog import ModelProfile
from viral_video.adapters.providers.registry import get_provider
from viral_video.probing.media import verify_video_decode


def prepare_voices(
    profile: ModelProfile,
    ep: Path,
    sid: str,
    entries: list[tuple[str, str]],
    audios: list[str],
    media: list[str],
    *,
    sync_audio: str | None = None,
) -> str | None:
    ordered = ([sync_audio] if sync_audio else []) + [r for _, r in entries] + list(audios)
    refs = list(dict.fromkeys(ordered))
    if not refs:
        return None
    if len(refs) > 1 and "multi_voice" not in profile.features:
        raise ValueError("Model lacks multi_voice")
    if profile.voice_mode == "media":
        if sync_audio and sync_audio not in media:
            media.append(sync_audio)
        for _, fitted in entries:
            if fitted not in media:
                media.append(fitted)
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
