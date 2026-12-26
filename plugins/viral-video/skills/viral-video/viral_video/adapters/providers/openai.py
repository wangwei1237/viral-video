"""OpenAI CLI image generation & editing provider."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile
from viral_video.adapters.providers import telemetry


class OpenAIProvider:
    provider_id = "openai"

    def render_video(self, profile: ModelProfile, **kwargs: Any) -> dict[str, Any]:
        raise ValueError("OpenAIProvider does not support video rendering")

    def collect_video(self, profile: ModelProfile, task_id: str, out_path: Path, details: dict[str, Any]) -> None:
        raise ValueError("OpenAIProvider does not support async video collection")

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if stage not in ("image", "edit"):
            raise ValueError(f"OpenAIProvider does not support stage {stage}")
        sub = "edit" if stage == "edit" else "generate"
        img_args = [sub, "--output-dir", str(payload["directory"]), "--name", str(payload["name"])]
        for image in payload.get("images", []) or []:
            img_args += ["--image", str(image)]

        size = payload.get("size")
        if size and ":" in str(size):
            w, h = map(int, str(size).split(":"))
            size = "1024x1024" if w == h else ("1024x1536" if w < h else "1536x1024")
        resolved = dict(payload, size=size) if size else dict(payload)
        for option in ("size", "model", "prompt"):
            if resolved.get(option):
                img_args += ["--" + option, str(resolved[option])]

        cmd = ["openai", "images", *img_args]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        elapsed_ms = (time.monotonic() - t0) * 1000
        telemetry.log_model_call(
            provider="openai",
            transport="openai_cli",
            stage=stage,
            kind=f"openai_image_{sub}",
            model=str(resolved.get("model") or "cli-default-unreported"),
            duration_ms=elapsed_ms,
            cmd=cmd,
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error=None if proc.returncode == 0 else (proc.stderr or "")[-500:],
            shot_hint=str(payload.get("name") or ""),
        )
        if proc.returncode:
            raise RuntimeError(f"{stage}/openai failed: {(proc.stderr or '')[-500:]}")
        return {"text": proc.stdout}
