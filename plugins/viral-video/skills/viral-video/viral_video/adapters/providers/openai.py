"""OpenAI CLI image generation & editing provider."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile, effective_model_id
from viral_video.adapters.providers import base, telemetry


def find_openai_binary() -> str:
    return base.find_cli_binary("openai", install_hint="brew install --cask openai")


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
        if not resolved.get("model"):
            eff = effective_model_id(profile)
            if eff and eff != profile.key:
                resolved["model"] = eff
        for option in ("size", "model", "prompt"):
            if resolved.get(option):
                img_args += ["--" + option, str(resolved[option])]

        openai_bin = find_openai_binary()
        cmd = [openai_bin, "images", *img_args]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=base.env_with_binary_dir(openai_bin))
        elapsed_ms = (time.monotonic() - t0) * 1000
        telemetry.log_model_call(
            provider="openai",
            transport="openai_cli",
            stage=stage,
            kind=f"openai_image_{sub}",
            model=str(resolved.get("model") or "cli-default-unreported"),
            duration_ms=elapsed_ms,
            cmd=["openai", "images", *img_args],
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error=None if proc.returncode == 0 else (proc.stderr or "")[-500:],
            shot_hint=str(payload.get("name") or ""),
        )
        if proc.returncode:
            raise RuntimeError(f"{stage}/openai failed: {(proc.stderr or '')[-500:]}")
        return {"text": proc.stdout}

    def discover_models(self, *, modality: str | None = None, limit: int = 6) -> dict[str, Any]:
        if modality and modality not in ("image", "edit"):
            return {"ready": base.has_cli_binary("openai"), "cli": "openai", "modalities": {}}
        if not base.has_cli_binary("openai"):
            return {"ready": False, "error": "openai CLI not installed"}
        openai_bin = find_openai_binary()
        proc = subprocess.run(
            [openai_bin, "images", "models", "--offline", "--all"],
            capture_output=True,
            text=True,
            timeout=15,
            env=base.env_with_binary_dir(openai_bin),
        )
        models: list[dict[str, str]] = []
        for line in (proc.stdout or "").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith(("Known ", "MODEL ", "Choose ", "openai ", "Visible ")):
                continue
            parts = stripped.split()
            if parts and (parts[0].startswith(("gpt-image-", "chatgpt-image", "dall-e-"))):
                models.append({"model": parts[0]})
        return {"ready": True, "cli": "openai", "modalities": {"image": models[:limit]}}
