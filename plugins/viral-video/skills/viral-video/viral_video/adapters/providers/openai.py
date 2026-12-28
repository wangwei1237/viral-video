"""OpenAI CLI provider (`openai images` + `openai responses` text/creative generation)."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile, effective_model_id
from viral_video.adapters.providers import base, telemetry

_TEXT_STAGES = frozenset({"text", "continuity", "creative", "script", "storyboard"})
_NON_TEXT_TOKENS = (
    "-healthcare",
    "gpt-image",
    "chatgpt-image",
    "dall-e",
    "gpt-live",
    "gpt-realtime",
    "gpt-audio",
    "gpt-transcribe",
    "whisper",
    "tts-",
    "text-embedding",
    "omni-moderation",
    "search-api",
    "babbage",
    "davinci",
    "sora",
)


def find_openai_binary() -> str:
    return base.find_cli_binary("openai", install_hint="brew install --cask openai")


def _is_general_text_model(item: Mapping[str, Any]) -> bool:
    mid = str(item.get("id") or "").strip()
    if not mid or item.get("shutdown_date"):
        return False
    low = mid.lower()
    if not low.startswith(("gpt-", "o1", "o3", "o4", "chat-")):
        return False
    return not any(tok in low for tok in _NON_TEXT_TOKENS)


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
        if stage in _TEXT_STAGES:
            model = str(payload.get("model") or effective_model_id(profile)).strip()
            resp_args = ["responses", "create"]
            if model and model != profile.key:
                resp_args += ["--model", model]
            if payload.get("system"):
                resp_args += ["--instructions", str(payload["system"])]
            max_out = payload.get("max_output_tokens") or payload.get("max_tokens")
            if max_out is not None:
                resp_args += ["--max-output-tokens", str(int(max_out))]
            resp_args += ["--input", str(payload["prompt"]), "--store=false", "--answer-only"]

            openai_bin = find_openai_binary()
            cmd = [openai_bin, *resp_args]
            t0 = time.monotonic()
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=base.env_with_binary_dir(openai_bin))
            elapsed_ms = (time.monotonic() - t0) * 1000
            telemetry.log_model_call(
                provider="openai",
                transport="openai_cli",
                stage=stage,
                kind="openai_responses_create",
                model=model or "cli-default",
                duration_ms=elapsed_ms,
                cmd=["openai", *resp_args],
                exit_code=proc.returncode,
                stdout=proc.stdout,
                stderr=proc.stderr,
                error=None if proc.returncode == 0 else (proc.stderr or "")[-500:],
            )
            if proc.returncode:
                raise RuntimeError(f"{stage}/openai failed: {(proc.stderr or proc.stdout or '')[-500:]}")
            return {"text": (proc.stdout or "").strip()}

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
        want_image = modality in (None, "image", "edit")
        want_text = modality in (None, *_TEXT_STAGES)
        if not (want_image or want_text):
            return {"ready": base.has_cli_binary("openai"), "cli": "openai", "modalities": {}}
        if not base.has_cli_binary("openai"):
            return {"ready": False, "error": "openai CLI not installed"}
        openai_bin = find_openai_binary()
        env = base.env_with_binary_dir(openai_bin)
        modalities: dict[str, list[dict[str, Any]]] = {}

        if want_image:
            proc = subprocess.run(
                [openai_bin, "images", "models", "--offline", "--all"],
                capture_output=True,
                text=True,
                timeout=15,
                env=env,
            )
            models: list[dict[str, Any]] = []
            for line in (proc.stdout or "").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith(("Known ", "MODEL ", "Choose ", "openai ", "Visible ")):
                    continue
                parts = stripped.split()
                if parts and (parts[0].startswith(("gpt-image-", "chatgpt-image", "dall-e-"))):
                    models.append({"model": parts[0]})
            modalities["image"] = models[:limit]

        if want_text:
            proc = subprocess.run(
                [openai_bin, "models", "list", "--format", "json", "--max-items", "100"],
                capture_output=True,
                text=True,
                timeout=20,
                env=env,
            )
            if proc.returncode != 0:
                modalities["text"] = [{"error": (proc.stderr or proc.stdout).strip()[-300:]}]
            else:
                try:
                    raw = json.loads(proc.stdout)
                    items = raw if isinstance(raw, list) else (raw.get("data") or raw.get("items") or [])
                    filtered = [it for it in items if isinstance(it, dict) and _is_general_text_model(it)]
                    filtered.sort(key=lambda it: int(it.get("created") or 0), reverse=True)
                    modalities["text"] = [
                        {"model": str(it["id"]), "created": it.get("created"), "owned_by": it.get("owned_by")}
                        for it in filtered[:limit]
                    ]
                except (json.JSONDecodeError, ValueError):
                    modalities["text"] = [{"raw": (proc.stdout or "")[:300]}]

        return {"ready": True, "cli": "openai", "modalities": modalities}
