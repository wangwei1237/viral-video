"""Custom external stdin/stdout JSON subprocess provider (`providers.json`)."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile, profile_supports_stage
from viral_video.adapters.providers import telemetry
from viral_video.ports.contracts import emit_task_event


class CommandProvider:
    provider_id = "command"

    def invoke_raw(self, profile: ModelProfile, stage: str, payload: Any) -> dict[str, Any]:
        if not profile_supports_stage(profile, stage):
            raise ValueError("Unsupported stage " + stage)
        t0 = time.monotonic()
        proc = subprocess.run(
            list(profile.command),
            input=json.dumps(dict(stage=stage, request=payload), default=str),
            capture_output=True,
            text=True,
            timeout=profile.timeout or 900,
        )
        elapsed_s = time.monotonic() - t0
        emit_task_event(profile.key, stage, {"exit": proc.returncode, "elapsed": elapsed_s})
        parsed: dict[str, Any] | None = None
        if proc.returncode == 0:
            try:
                raw = json.loads(proc.stdout)
                if isinstance(raw, dict):
                    parsed = raw
            except ValueError:
                parsed = None
        req_model = str(payload.get("model") or "").strip() if isinstance(payload, Mapping) else ""
        telemetry.log_model_call(
            provider=profile.key,
            transport="subprocess",
            stage=stage,
            kind=f"command_{stage}",
            model=req_model or profile.default_model or profile.key,
            duration_ms=elapsed_s * 1000,
            cmd=list(profile.command),
            exit_code=proc.returncode,
            task_id=str(parsed["task_id"]) if (parsed and parsed.get("task_id")) else None,
            request=payload,
            response=parsed,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error=None if (proc.returncode == 0 and parsed and not parsed.get("error")) else (proc.stderr or "invalid adapter result")[-500:],
        )
        if proc.returncode:
            raise RuntimeError(f"{profile.key} exited {proc.returncode}")
        if not isinstance(parsed, dict) or parsed.get("error"):
            raise ValueError("Adapter returned invalid result")
        if parsed.get("task_id"):
            emit_task_event(profile.key, stage, {"task_id": str(parsed["task_id"])})
        return parsed

    def render_video(
        self,
        profile: ModelProfile,
        *,
        kind: str,
        prompt: str,
        media: list[Any] | None = None,
        voice: Any = None,
        duration: int,
        out_path: Path,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            raise FileExistsError(out)
        req = dict(kind=kind, prompt=prompt, media=media or [], voice=voice, duration=duration, out_path=str(out), extra=extra or {})
        result = self.invoke_raw(profile, "video", req)
        if profile.async_collect:
            self.collect_video(profile, str(result["task_id"]), out, {})
        return dict(result, video_path=str(out), model=result.get("model", profile.key))

    def collect_video(
        self,
        profile: ModelProfile,
        task_id: str,
        out_path: Path,
        details: dict[str, Any],
    ) -> None:
        self.invoke_raw(profile, "collect", dict(task_id=task_id, out_path=str(out_path)))

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        return self.invoke_raw(profile, stage, payload)
