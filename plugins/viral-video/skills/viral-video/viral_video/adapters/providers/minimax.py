"""MiniMax unified CLI provider (`mmx` CLI: MiniMax-H3 / Hailuo video, H3-Image, speech-2.8-hd, ASR, text, search)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile, effective_model_id
from viral_video.adapters.providers import base, http, telemetry
from viral_video.core import settings
from viral_video.ports.contracts import emit_task_event

_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"}
_SUCCESS_STATUSES = {"succeeded", "success", "completed", "finished"}
_FAILED_STATUSES = {"failed", "failure", "canceled", "cancelled", "expired"}


def find_mmx_binary() -> str:
    return base.find_cli_binary("mmx", install_hint="npm install -g mmx-cli")


def _is_transient(stderr: str) -> bool:
    return base.is_transient_error(stderr)


def _media_modality(ref: Path | str) -> str:
    s = str(ref).split("?", 1)[0].split("#", 1)[0]
    ext = Path(s).suffix.lower()
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    return "image"


def _is_h3_video_model(model: str | None) -> bool:
    return bool(model) and str(model).strip().lower().startswith("minimax-h3")


def _normalize_h3_resolution(raw: Any) -> str | None:
    if raw is None:
        return None
    val = str(raw).strip().upper()
    if not val:
        return None
    if val in {"480P", "720P", "768P"}:
        return "768P"
    if val in {"1080P", "2K", "1440P"}:
        return "2K"
    return val


def _mmx_global_flags(extra: Mapping[str, Any]) -> list[str]:
    flags: list[str] = ["--output", "json", "--non-interactive", "--no-color"]
    if extra.get("region"):
        flags += ["--region", str(extra["region"])]
    if extra.get("base_url"):
        flags += ["--base-url", str(extra["base_url"])]
    if extra.get("api_key"):
        flags += ["--api-key", str(extra["api_key"])]
    return flags


def _run_mmx(
    args: list[str],
    *,
    stage: str,
    kind: str,
    model: str | None = None,
    task_id: str | None = None,
    timeout: int = 300,
    shot_hint: str | None = None,
    extra: Mapping[str, Any] | None = None,
) -> subprocess.CompletedProcess:
    mmx_bin = find_mmx_binary()
    full_args = [*_mmx_global_flags(extra or {}), *args]
    cmd = [mmx_bin, *full_args]
    env = base.env_with_binary_dir(mmx_bin)

    inferred_model = model
    if not inferred_model and "--model" in args:
        idx = args.index("--model")
        if idx + 1 < len(args):
            inferred_model = args[idx + 1]

    max_attempts = 3 if kind in ("mmx_video_poll", "mmx_video_download") else 1
    last_err: RuntimeError | None = None
    for attempt in range(max_attempts):
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(settings.SKILL_ROOT), env=env)
        elapsed_ms = (time.monotonic() - t0) * 1000
        telemetry.log_model_call(
            provider="minimax",
            transport="mmx_cli",
            stage=stage,
            kind=kind,
            model=inferred_model,
            task_id=task_id,
            duration_ms=elapsed_ms,
            cmd=["mmx", *full_args],
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error=None if proc.returncode == 0 else (proc.stderr or "")[-500:],
            shot_hint=shot_hint,
        )
        if proc.returncode == 0:
            return proc
        safe_args = " ".join(telemetry.redact_argv(full_args))
        err = RuntimeError(f"mmx exited {proc.returncode}\nCMD: mmx {safe_args}\nSTDERR:\n{(proc.stderr or '')[-2000:]}")
        if attempt + 1 < max_attempts and _is_transient(proc.stderr or ""):
            backoff = 2**attempt
            print(f"mmx transient error (attempt {attempt + 1}/{max_attempts}), retrying in {backoff}s", file=sys.stderr)
            time.sleep(backoff)
            last_err = err
            continue
        raise err
    assert last_err is not None
    raise last_err


def _json_stdout(proc: subprocess.CompletedProcess) -> dict[str, Any]:
    text = (proc.stdout or "").strip()
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(
            f"mmx returned non-JSON stdout\nSTDOUT:\n{text[-2000:]}\nSTDERR:\n{(proc.stderr or '')[-2000:]}"
        ) from exc
    if isinstance(data, list):
        return {"items": data}
    if not isinstance(data, dict):
        raise RuntimeError(f"mmx returned unexpected JSON: {data!r}")
    return data


def _extract_chat_text(raw_stdout: str) -> str:
    text = (raw_stdout or "").strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return text
    if isinstance(data, dict):
        for key in ("text", "reply", "content", "output"):
            val = data.get(key)
            if isinstance(val, str):
                return val
            if isinstance(val, list):
                parts = [
                    str(item.get("text") or "")
                    for item in val
                    if isinstance(item, dict) and item.get("text")
                ]
                if parts:
                    return "\n".join(parts)
        choices = data.get("choices")
        if isinstance(choices, list) and choices:
            msg = choices[0].get("message") if isinstance(choices[0], dict) else None
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
    return text


def _wait_and_download_mmx(
    task_id: str,
    out_path: Path,
    *,
    model: str,
    timeout_s: int,
    extra: Mapping[str, Any] | None = None,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout_s
    poll_s = max(3, settings.render_poll_s())
    is_h3 = _is_h3_video_model(model)
    poll_args = ["video", "task", "get", "--task-id", task_id]
    if is_h3:
        poll_args += ["--model", model]

    while time.time() < deadline:
        proc = _run_mmx(
            poll_args,
            stage="video",
            kind="mmx_video_poll",
            model=model,
            task_id=task_id,
            timeout=60,
            extra=extra,
        )
        data = _json_stdout(proc)
        task_obj = data.get("task") if isinstance(data.get("task"), dict) else {}
        status = str(data.get("status") or task_obj.get("status") or "").strip().lower()
        if status in _SUCCESS_STATUSES:
            direct_url = (
                data.get("url")
                or data.get("video_url")
                or (task_obj.get("content") or {}).get("url")
            )
            file_id = data.get("file_id") or data.get("fileId")
            if direct_url:
                http.download_file(str(direct_url), out_path, timeout=300)
                return
            if file_id:
                _run_mmx(
                    ["--quiet", "video", "download", "--file-id", str(file_id), "--out", str(out_path)],
                    stage="video",
                    kind="mmx_video_download",
                    model=model,
                    task_id=task_id,
                    timeout=300,
                    extra=extra,
                )
                return
            raise RuntimeError(f"mmx video task {task_id} succeeded without url or file_id: {data}")
        if status in _FAILED_STATUSES:
            raise RuntimeError(f"mmx video task {task_id} {status}: {json.dumps(data, ensure_ascii=False)}")
        time.sleep(poll_s)
    raise TimeoutError(f"mmx video task {task_id} timed out after {timeout_s}s")


class MinimaxProvider:
    provider_id = "minimax"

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
        extra = extra or {}
        media = media or []
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        model = str(extra.get("model") or effective_model_id(profile, kind))
        is_h3 = _is_h3_video_model(model)

        images = [m for m in media if _media_modality(m) == "image"]
        ref_videos = [m for m in media if _media_modality(m) == "video"]
        ref_audios: list[Any] = []
        seen_audio: set[str] = set()
        for a in ([voice] if voice is not None else []) + [m for m in media if _media_modality(m) == "audio"]:
            key = str(a)
            if key not in seen_audio:
                seen_audio.add(key)
                ref_audios.append(a)

        args: list[str] = ["--quiet", "video", "generate", "--model", model, "--prompt", prompt, "--async"]

        if is_h3:
            lo, hi = profile.seconds or (4, 15)
            clamped_dur = max(lo, min(hi, int(duration)))
            args += ["--duration", str(clamped_dur)]
            norm_res = _normalize_h3_resolution(extra.get("resolution"))
            if norm_res:
                args += ["--resolution", norm_res]
            if extra.get("ratio"):
                args += ["--ratio", str(extra["ratio"])]

            if kind == "t2v":
                pass
            elif kind == "i2v":
                first = extra.get("first_frame_url") or (images[0] if images else None)
                if not first:
                    raise ValueError("i2v requires at least one image media (first frame)")
                args += ["--image", str(first)]
                if extra.get("last_frame_url"):
                    args += ["--last-frame", str(extra["last_frame_url"])]
            elif kind == "r2v":
                first_ref = extra.get("first_frame_url")
                if first_ref and not images and not ref_videos and not ref_audios:
                    # Pure frame-bridge mode without reference_* inputs (MiniMax-H3 forbids mixing frame & reference inputs).
                    args += ["--image", str(first_ref)]
                    if extra.get("last_frame_url"):
                        args += ["--last-frame", str(extra["last_frame_url"])]
                else:
                    all_ref_imgs: list[Any] = []
                    seen_ref_img: set[str] = set()
                    for img in ([first_ref] if first_ref else []) + images:
                        k_img = str(img)
                        if k_img not in seen_ref_img:
                            seen_ref_img.add(k_img)
                            all_ref_imgs.append(img)
                    lim = profile.limits
                    if (
                        (lim.images is not None and len(all_ref_imgs) > lim.images)
                        or (lim.videos is not None and len(ref_videos) > lim.videos)
                        or (lim.audios is not None and len(ref_audios) > lim.audios)
                    ):
                        raise ValueError(
                            f"H3 reference limit exceeded ({lim.images} images, {lim.videos} videos, {lim.audios} audio clips)"
                        )
                    if lim.exclusive_last_frame and extra.get("last_frame_url"):
                        raise ValueError("H3 last-frame and multimodal references are mutually exclusive")
                    for img in all_ref_imgs:
                        args += ["--reference-image", str(img)]
                    for vid in ref_videos:
                        args += ["--reference-video", str(vid)]
                    has_visual_ref = bool(all_ref_imgs or ref_videos)
                    if lim.requires_visual and ref_audios and not has_visual_ref:
                        raise ValueError("MiniMax-H3 --reference-audio requires at least one reference image or video")
                    for aud in ref_audios:
                        args += ["--reference-audio", str(aud)]
            else:
                raise ValueError(f"unknown kind: {kind}")
        else:
            if kind == "i2v":
                first = extra.get("first_frame_url") or (images[0] if images else None)
                if not first:
                    raise ValueError("i2v requires at least one image media")
                if model.upper().startswith("S2V"):
                    args += ["--subject-image", str(first)]
                else:
                    args += ["--image", str(first)]
                if extra.get("last_frame_url"):
                    args += ["--last-frame", str(extra["last_frame_url"])]
            elif kind == "r2v":
                raise ValueError(f"{model} does not support r2v")
            elif kind != "t2v":
                raise ValueError(f"unknown kind: {kind}")

        started = time.time()
        proc = _run_mmx(args, stage="video", kind="mmx_video_submit", model=model, timeout=120, extra=extra)
        data = _json_stdout(proc)
        task_id = data.get("taskId") or data.get("task_id") or (data.get("output") or {}).get("task_id")
        if not task_id:
            raise RuntimeError(f"mmx async submit returned no taskId: {data}")

        private = bool(extra.get("api_key"))
        emit_task_event(
            profile.key,
            "video",
            dict(task_id=str(task_id)),
            dict(model=model, region=extra.get("region"), base_url=None if private else extra.get("base_url")),
        )
        _wait_and_download_mmx(
            str(task_id),
            out_path,
            model=model,
            timeout_s=settings.render_timeout_s(),
            extra=extra,
        )
        elapsed = time.time() - started
        if not out_path.is_file():
            raise RuntimeError(f"mmx finished task {task_id} without video at {out_path}")
        return {
            "video_path": str(out_path),
            "model": model,
            "elapsed_s": round(elapsed, 2),
            "task_id": str(task_id),
        }

    def collect_video(
        self,
        profile: ModelProfile,
        task_id: str,
        out_path: Path,
        details: dict[str, Any],
    ) -> None:
        model = str(details.get("model") or effective_model_id(profile))
        _wait_and_download_mmx(
            task_id,
            out_path,
            model=model,
            timeout_s=settings.render_timeout_s(),
            extra=details,
        )

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if stage in ("image", "edit"):
            model = str(payload.get("model") or effective_model_id(profile))
            max_imgs = profile.limits.images
            if max_imgs is not None and len(payload.get("images") or []) > max_imgs and model.lower().startswith("minimax-h3-image"):
                raise ValueError(f"H3-Image accepts up to {max_imgs} reference images")
            if stage == "edit" and model.lower().startswith("image-01"):
                raise ValueError("image-01 cannot edit. Select an editing model explicitly")
            args = [
                "image",
                "generate",
                "--model",
                model,
                "--prompt",
                str(payload["prompt"]),
                "--out-dir",
                str(payload["directory"]),
                "--out-prefix",
                str(payload["name"]),
            ]
            raw_size = str(payload.get("size") or "").strip()
            if raw_size:
                if ":" in raw_size:
                    args += ["--aspect-ratio", raw_size]
                else:
                    args += ["--size", raw_size]
            for img in payload.get("images") or []:
                args += ["--image", str(img)]
            proc = _run_mmx(
                args,
                stage=stage,
                kind=f"mmx_{stage}",
                model=model,
                timeout=300,
                shot_hint=str(payload.get("name") or ""),
                extra=payload,
            )
            return {"text": proc.stdout}

        if stage == "speech":
            out_path = Path(payload["output"])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            model = str(payload.get("model") or effective_model_id(profile))
            ext = out_path.suffix.lower().lstrip(".")
            fmt = ext if ext in {"mp3", "pcm", "flac", "wav", "opus"} else "mp3"
            args = [
                "speech",
                "synthesize",
                "--model",
                model,
                "--text",
                str(payload["text"]),
                "--format",
                fmt,
                "--out",
                str(out_path),
            ]
            voice = str(payload.get("voice") or "").strip()
            if voice and voice != "default":
                args += ["--voice", voice]
            if payload.get("rate") is not None:
                args += ["--speed", str(payload["rate"])]
            lang = str(payload.get("language") or "").strip()
            if lang and lang != "Auto":
                args += ["--language", lang]
            proc = _run_mmx(args, stage="speech", kind="mmx_speech_synthesize", model=model, timeout=300, extra=payload)
            return {"text": proc.stdout or str(out_path)}

        if stage == "asr":
            args = ["speech", "transcribe", "--file", str(payload["input"])]
            model = str(payload.get("model") or effective_model_id(profile))
            if model:
                args += ["--model", model]
            if payload.get("language"):
                args += ["--language", str(payload["language"])]
            proc = _run_mmx(args, stage="asr", kind="mmx_speech_transcribe", model=model or None, timeout=300, extra=payload)
            data = _json_stdout(proc)
            return {"text": str(data.get("text") or proc.stdout)}

        if stage in ("text", "continuity", "creative", "script", "storyboard"):
            model = str(payload.get("model") or effective_model_id(profile))
            args = ["text", "chat", "--model", model, "--message", str(payload["prompt"])]
            if payload.get("system"):
                args += ["--system", str(payload["system"])]
            if payload.get("max_tokens") is not None:
                args += ["--max-tokens", str(int(payload["max_tokens"]))]
            if payload.get("temperature") is not None:
                args += ["--temperature", str(payload["temperature"])]
            proc = _run_mmx(args, stage=stage, kind="mmx_text_chat", model=model, timeout=300, extra=payload)
            return {"text": _extract_chat_text(proc.stdout)}

        if stage == "search":
            args = ["search", "query", "--q", str(payload["query"])]
            proc = _run_mmx(args, stage="search", kind="mmx_search_query", timeout=120, extra=payload)
            return _json_stdout(proc)

        raise ValueError(f"MinimaxProvider does not support stage {stage}")

    def discover_models(self, *, modality: str | None = None, limit: int = 6) -> dict[str, Any]:
        if not base.has_cli_binary("mmx"):
            return {"ready": False, "error": "mmx CLI not installed"}
        mmx_bin = find_mmx_binary()
        proc = subprocess.run(
            [mmx_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            env=base.env_with_binary_dir(mmx_bin),
        )
        ver = (proc.stdout or "").strip() if proc.returncode == 0 else "unknown"
        curated = {
            "video": [
                {"model": "MiniMax-H3", "tier": "V2", "notes": "text/image/video/audio refs, 4-15s, 768P/2K"},
                {"model": "MiniMax-Hailuo-2.3", "tier": "V1", "notes": "T2V / I2V"},
                {"model": "MiniMax-Hailuo-2.3-Fast", "tier": "V1-fast", "notes": "fast I2V"},
            ],
            "image": [
                {"model": "MiniMax-H3-Image", "notes": "T2I + 1-16 reference image editing, 1K/2K/4K"},
                {"model": "image-01", "notes": "standard T2I"},
            ],
            "speech": [
                {"model": "speech-2.8-hd", "notes": "latest HD synchronous TTS"},
                {"model": "speech-2.6-hd", "notes": "2.6 series synchronous TTS"},
            ],
            "text": [
                {"model": "MiniMax-M4", "notes": "1M context, text+image input, max reasoning"},
                {"model": "MiniMax-M3.1-Flash", "notes": "524K context, fast multimodal"},
            ],
            "asr": [
                {"model": "asr-1.0", "notes": "audio transcription"},
            ],
        }
        norm_mod = "text" if modality in ("creative", "script", "storyboard", "continuity") else modality
        targets = {norm_mod: curated[norm_mod][:limit]} if norm_mod in curated else {k: v[:limit] for k, v in curated.items()}
        return {"ready": True, "cli": "mmx", "cli_version": ver, "modalities": targets}
