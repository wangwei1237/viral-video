"""Multimodal service adapter: request contract validation, output snapshotting, and media verification.

Sub-tier 3.1 branch rules:
- Zero imports from sibling modality adapters (`video`, `review`).
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import TEXT_COMPAT_STAGES, ModelProfile, effective_model_id
from viral_video.adapters.providers.registry import get_provider
from viral_video.core import settings
from viral_video.ports.contracts import ServiceRequest
from viral_video.probing.media import verify_audio, verify_image


def _atempo_chain(rate: float) -> str:
    parts: list[str] = []
    remaining = rate
    while remaining < 0.5:
        parts.append("atempo=0.5")
        remaining /= 0.5
    while remaining > 2.0:
        parts.append("atempo=2.0")
        remaining /= 2.0
    parts.append(f"atempo={remaining:.3f}")
    return ",".join(parts)


def _apply_speech_rate(out_path: Path, rate: float) -> None:
    if abs(rate - 1.0) < 0.01 or not out_path.is_file():
        return
    with tempfile.NamedTemporaryFile(dir=out_path.parent, suffix=out_path.suffix or ".wav", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(out_path), "-filter:a", _atempo_chain(rate), "-vn", str(tmp)],
            check=True,
            capture_output=True,
            timeout=60,
        )
        tmp.replace(out_path)
    finally:
        tmp.unlink(missing_ok=True)


def execute(profile: ModelProfile, stage: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    req = ServiceRequest(stage, payload)
    req.validate()
    provider = get_provider(profile.provider)
    if profile.provider == "agent":
        return provider.invoke_service(profile, stage, payload)
    before = req.snapshot()
    data = provider.invoke_service(profile, stage, payload)
    if stage == "speech" and profile.transport == "dashscope_http":
        _apply_speech_rate(Path(payload["output"]), float(payload.get("rate", 1.0)))
    verified = req.verify(data, before=before, verify_image=verify_image, verify_audio=verify_audio)
    if stage in TEXT_COMPAT_STAGES:
        enriched = dict(verified)
        enriched.setdefault("stage", stage)
        enriched.setdefault("provider", profile.provider)
        enriched.setdefault("profile", profile.key)
        enriched.setdefault("model", str(payload.get("model") or effective_model_id(profile)))
        out_raw = payload.get("output")
        if out_raw:
            out_path = settings.safe_workspace_path(str(out_raw))
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(str(enriched["text"]), encoding="utf-8")
            enriched["output"] = str(out_path)
        return enriched
    return verified
