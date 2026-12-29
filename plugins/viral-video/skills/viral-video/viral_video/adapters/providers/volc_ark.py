"""Volcengine Ark provider supporting both `arkcli` CLI (`ark_cli`) and Ark v3 async HTTP (`ark_http`)."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from viral_video.adapters.models.catalog import ModelProfile, effective_model_id
from viral_video.adapters.providers import base, http, telemetry
from viral_video.core import settings
from viral_video.ports.contracts import IMAGE_EXTS, emit_task_event

_REMOTE_PREFIXES = ("http://", "https://", "asset://", "data:", "tos://")
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
_SUCCESS_STATUSES = {"succeeded", "success", "completed"}
_FAILED_STATUSES = {"failed", "canceled", "cancelled", "expired"}

_ARKCLI_SEEDREAM_SIZES: dict[str, str] = {
    "1:1": "2048x2048",
    "9:16": "1440x2560",
    "16:9": "2560x1440",
    "3:4": "1728x2304",
    "4:3": "2304x1728",
    "21:9": "2944x1280",
}
_ARKCLI_AGENT_ENV: dict[str, str] = {
    "ARKCLI_NO_UPDATE_NOTIFIER": "1",
    "ARKCLI_NO_TUI": "1",
    "ARKCLI_NO_GALLERY": "1",
    "ARKCLI_CALLER_TYPE": "ai_agent",
    "ARKCLI_CALLER_NAME": "viral-video",
    "ARKCLI_SKILL_NAME": "viral-video",
}


def find_arkcli_binary() -> str:
    return base.find_cli_binary("arkcli", install_hint="npm install -g @volcengine/ark-cli --include=optional")


def _is_transient(stderr: str) -> bool:
    return base.is_transient_error(stderr)


def _ark_base() -> str:
    return (
        os.environ.get("ARK_BASE_URL")
        or os.environ.get("SEEDANCE2_BASE_URL")
        or "https://ark.cn-beijing.volces.com/api/v3"
    ).rstrip("/")


def _api_key() -> str:
    key = os.environ.get("ARK_API_KEY") or os.environ.get("VOLCENGINE_API_KEY")
    if not key:
        raise RuntimeError("ARK_API_KEY is not set; Volcengine Ark HTTP transport needs it.")
    return key


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {_api_key()}", "Content-Type": "application/json"}


def _suffix_for(ref: str | Path) -> str:
    if isinstance(ref, Path):
        return ref.suffix.lower()
    if ref.startswith("data:"):
        mime = ref.split(";", 1)[0].removeprefix("data:").lower()
        return {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/webp": ".webp",
            "video/mp4": ".mp4",
            "audio/mpeg": ".mp3",
            "audio/mp3": ".mp3",
            "audio/wav": ".wav",
        }.get(mime, "")
    if ref.startswith(("http://", "https://", "tos://")):
        return Path(urlparse(ref).path).suffix.lower()
    return Path(ref).suffix.lower()


def _media_type_for(ref: str | Path, *, default: str = "image") -> str:
    suffix = _suffix_for(ref)
    if suffix in _IMAGE_EXTS:
        return "image"
    if suffix in _VIDEO_EXTS:
        return "video"
    if suffix in _AUDIO_EXTS:
        return "audio"
    return default


def _ref_url(ref: str | Path, *, expected: str) -> str:
    if isinstance(ref, str) and ref.startswith(_REMOTE_PREFIXES):
        return ref
    path = Path(ref).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"media file not found: {path}")
    if expected == "image":
        if path.suffix.lower() not in _IMAGE_EXTS:
            raise ValueError(f"VolcArk local references only support images; got {path}")
        mime = mimetypes.guess_type(str(path))[0] or "image/png"
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    if expected == "audio":
        if path.suffix.lower() not in _AUDIO_EXTS:
            raise ValueError(f"VolcArk local audio references only support audio files; got {path}")
        mime = mimetypes.guess_type(str(path))[0] or "audio/mpeg"
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    raise ValueError(
        "VolcArk HTTP only auto-embeds local image/audio files. "
        f"Use arkcli transport (`volc_ark:arkcli`) or pass an http(s):// / asset:// URL for {expected}: {path}"
    )


def _arkcli_input_arg(ref: str | Path, role: str | None = None) -> str:
    raw = str(ref)
    if raw.startswith(("http://", "https://", "tos://", "asset://")):
        target = raw
    else:
        path = Path(ref).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"arkcli input file not found: {path}")
        target = f"@{path}"
    return f"{role}:{target}" if role else target


def _content_item(media_type: str, url: str, role: str) -> dict[str, Any]:
    key = f"{media_type}_url"
    return {"type": key, key: {"url": url}, "role": role}


def _normalise_resolution(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("P"):
        text = text[:-1] + "p"
    if text.endswith("K"):
        text = text[:-1] + "k"
    return text


def _is_seedance_25_plus(model: str) -> bool:
    low = (model or "").strip().lower()
    return any(
        low.startswith(prefix)
        for prefix in (
            "doubao-seedance-2-5",
            "doubao-seedance-2-6",
            "doubao-seedance-2.5",
            "doubao-seedance-2.6",
            "seedance-2.5",
            "seedance-2.6",
        )
    )


def _resolve_seedance_ratio(
    *,
    model: str,
    kind: str,
    media: list[Any],
    voice: Any,
    extra: Mapping[str, Any],
    raw_ratio: Any,
) -> str | None:
    ratio = str(raw_ratio).strip() if raw_ratio else None
    if not _is_seedance_25_plus(model):
        return ratio
    uses_frame_mode = (kind == "i2v") or (
        kind == "r2v" and bool(extra.get("first_frame_url")) and not media and voice is None
    )
    task_type = str(extra.get("omni_reference_task_type") or "").strip().lower()
    if uses_frame_mode or task_type in {"edit", "extend"}:
        # Seedance 2.5+ strictly requires ratio="adaptive" on first/last-frame, edit, and extend tasks.
        return "adaptive"
    return ratio


def _build_content(
    *,
    kind: str,
    prompt: str,
    media: list[str | Path],
    voice: str | Path | None,
    extra: dict[str, Any],
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    first_frame = extra.get("first_frame_url")
    last_frame = extra.get("last_frame_url")
    if kind == "t2v":
        return content
    if kind == "i2v":
        ref = first_frame or (media[0] if media else None)
        if not ref:
            raise ValueError("i2v requires media[0] or --first-frame")
        content.append(_content_item("image", _ref_url(ref, expected="image"), "first_frame"))
        if last_frame:
            content.append(_content_item("image", _ref_url(last_frame, expected="image"), "last_frame"))
        return content
    if kind == "r2v":
        if first_frame and not media and voice is None:
            content.append(_content_item("image", _ref_url(first_frame, expected="image"), "first_frame"))
            if last_frame:
                content.append(_content_item("image", _ref_url(last_frame, expected="image"), "last_frame"))
            return content
        image_items: list[dict[str, Any]] = []
        video_items: list[dict[str, Any]] = []
        audio_items: list[dict[str, Any]] = []
        if first_frame:
            explicit_role = os.environ.get("SEEDANCE2_FIRST_FRAME_ROLE", "").strip()
            role = explicit_role or "reference_image"
            image_items.append(_content_item("image", _ref_url(first_frame, expected="image"), role))
        for ref in media:
            media_type = _media_type_for(ref, default="image")
            role = {"image": "reference_image", "video": "reference_video", "audio": "reference_audio"}[media_type]
            item = _content_item(media_type, _ref_url(ref, expected=media_type), role)
            if media_type == "image":
                image_items.append(item)
            elif media_type == "video":
                video_items.append(item)
            else:
                audio_items.append(item)
        if voice is not None:
            audio_items.append(_content_item("audio", _ref_url(voice, expected="audio"), "reference_audio"))
        content.extend(image_items)
        content.extend(video_items)
        content.extend(audio_items)
        return content
    raise ValueError(f"unknown kind: {kind}")


def _extract_task_id(data: dict[str, Any]) -> str | None:
    for key in ("task_id", "id"):
        if data.get(key):
            return str(data[key])
    for key in ("output", "data", "task"):
        nested = data.get(key)
        if isinstance(nested, dict):
            value = nested.get("task_id") or nested.get("id")
            if value:
                return str(value)
    return None


def _request_ark(
    method: str,
    endpoint: str,
    *,
    model: str,
    kind: str,
    body: dict[str, Any] | None = None,
    task_id: str | None = None,
    prompt_for_log: str | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    max_attempts = 3 if method.upper() == "GET" and kind == "video_wait" else 1
    status_code, data = http.request_json(method, endpoint, headers=_headers(), body=body, timeout=60, max_attempts=max_attempts)
    elapsed_ms = (time.monotonic() - t0) * 1000
    ok = 200 <= status_code < 300 and isinstance(data, dict)
    resolved_tid = task_id or (_extract_task_id(data) if isinstance(data, dict) else None)
    log_req = dict(body, prompt=prompt_for_log) if (isinstance(body, dict) and prompt_for_log) else body
    telemetry.log_model_call(
        provider="volc_ark",
        transport="ark_http",
        stage="video",
        kind=kind,
        model=model,
        duration_ms=elapsed_ms,
        endpoint=endpoint,
        task_id=resolved_tid,
        request=log_req,
        response=data,
        error=None if ok else f"HTTP {status_code}: {json.dumps(data, ensure_ascii=False)[:1200]}",
    )
    return http.ensure_ok(status_code, data, context="VolcArk")


def _status(data: dict[str, Any]) -> str:
    value = data.get("status")
    if isinstance(value, dict):
        value = value.get("phase") or value.get("status")
    if not value and isinstance(data.get("output"), dict):
        value = data["output"].get("task_status")
    return str(value or "").strip().lower()


def _content_dicts(data: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for container in (data, data.get("data"), data.get("output")):
        if not isinstance(container, dict):
            continue
        content = container.get("content")
        if isinstance(content, dict):
            out.append(content)
        elif isinstance(content, list):
            out.extend(x for x in content if isinstance(x, dict))
    return out


def _extract_video_url(data: dict[str, Any]) -> str | None:
    if data.get("output_url"):
        return str(data["output_url"])
    for obj in _content_dicts(data):
        if obj.get("video_url"):
            val = obj["video_url"]
            return val.get("url") if isinstance(val, dict) else str(val)
        if obj.get("url") and obj.get("type") in (None, "video_url", "video"):
            return str(obj["url"])
    for container in (data, data.get("data"), data.get("output")):
        if isinstance(container, dict) and container.get("video_url"):
            return str(container["video_url"])
    return None


def _extract_last_frame_url(data: dict[str, Any]) -> str | None:
    for obj in _content_dicts(data):
        if obj.get("last_frame_url"):
            return str(obj["last_frame_url"])
    if data.get("last_frame_url"):
        return str(data["last_frame_url"])
    return None


def _submit(model: str, body: dict[str, Any], *, prompt_for_log: str | None = None) -> str:
    endpoint = f"{_ark_base()}/contents/generations/tasks"
    data = _request_ark("POST", endpoint, model=model, kind="video_submit", body=body, prompt_for_log=prompt_for_log)
    task_id = _extract_task_id(data)
    if not task_id:
        raise RuntimeError(f"VolcArk submit returned no task id: {data}")
    return task_id


def _wait(task_id: str, model: str, timeout_s: int) -> dict[str, Any]:
    endpoint = f"{_ark_base()}/contents/generations/tasks/{task_id}"
    deadline = time.time() + timeout_s
    poll = max(2, int(os.environ.get("SEEDANCE2_POLL_INTERVAL", os.environ.get("VIRAL_POLL_INTERVAL", "10"))))
    while time.time() < deadline:
        data = _request_ark("GET", endpoint, model=model, kind="video_wait", task_id=task_id)
        st = _status(data)
        if st in _SUCCESS_STATUSES:
            if not _extract_video_url(data):
                raise RuntimeError(f"task {task_id} succeeded but returned no video_url: {data}")
            return data
        if st in _FAILED_STATUSES:
            raise RuntimeError(f"task {task_id} {st}: {data}")
        time.sleep(poll)
        poll = min(poll + 2, 15)
    raise TimeoutError(f"task {task_id} timed out after {timeout_s}s")


def _run_arkcli(
    args: list[str],
    *,
    stage: str,
    kind: str,
    model: str | None = None,
    task_id: str | None = None,
    timeout: int = 300,
    shot_hint: str | None = None,
) -> subprocess.CompletedProcess:
    ark_bin = find_arkcli_binary()
    cmd = [ark_bin, *args]
    env = base.env_with_binary_dir(ark_bin, _ARKCLI_AGENT_ENV)
    inferred_model = model
    if not inferred_model and "--model" in args:
        idx = args.index("--model")
        if idx + 1 < len(args):
            inferred_model = args[idx + 1]

    max_attempts = 3 if kind in ("arkcli_video_poll", "arkcli_video_download") else 1
    last_err: RuntimeError | None = None
    for attempt in range(max_attempts):
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(settings.SKILL_ROOT), env=env)
        elapsed_ms = (time.monotonic() - t0) * 1000
        telemetry.log_model_call(
            provider="volc_ark",
            transport="ark_cli",
            stage=stage,
            kind=kind,
            model=inferred_model,
            task_id=task_id,
            duration_ms=elapsed_ms,
            cmd=["arkcli", *args],
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error=None if proc.returncode == 0 else (proc.stderr or "")[-500:],
            shot_hint=shot_hint,
        )
        if proc.returncode == 0:
            return proc
        safe_args = " ".join(telemetry.redact_argv(args))
        err = RuntimeError(f"arkcli exited {proc.returncode}\nCMD: arkcli {safe_args}\nSTDERR:\n{(proc.stderr or '')[-2000:]}")
        if attempt + 1 < max_attempts and _is_transient(proc.stderr or ""):
            backoff = 2**attempt
            print(f"arkcli transient error (attempt {attempt + 1}/{max_attempts}), retrying in {backoff}s", file=sys.stderr)
            time.sleep(backoff)
            last_err = err
            continue
        raise err
    assert last_err is not None
    raise last_err


def _json_stdout(proc: subprocess.CompletedProcess) -> dict[str, Any]:
    try:
        data = json.loads(proc.stdout)
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(
            f"arkcli returned non-JSON stdout\nSTDOUT:\n{(proc.stdout or '')[-2000:]}\nSTDERR:\n{(proc.stderr or '')[-2000:]}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"arkcli returned unexpected JSON: {data!r}")
    return data


def _arkcli_context_flags(extra: Mapping[str, Any]) -> list[str]:
    flags: list[str] = []
    if extra.get("profile"):
        flags += ["--profile", str(extra["profile"])]
    if extra.get("base_url"):
        flags += ["--base-url", str(extra["base_url"])]
    if extra.get("api_key"):
        flags += ["--api-key", str(extra["api_key"])]
    return flags


def _build_arkcli_video_inputs(
    *,
    kind: str,
    media: list[Any],
    voice: Any,
    extra: dict[str, Any],
) -> list[str]:
    first_frame = extra.get("first_frame_url")
    last_frame = extra.get("last_frame_url")
    if kind == "t2v":
        return []
    if kind == "i2v":
        ref = first_frame or (media[0] if media else None)
        if not ref:
            raise ValueError("i2v requires media[0] or first_frame_url")
        flags = ["--input", _arkcli_input_arg(ref, "first_frame")]
        if last_frame:
            flags += ["--input", _arkcli_input_arg(last_frame, "last_frame")]
        return flags
    if kind == "r2v":
        flags = []
        if first_frame and not media and voice is None:
            flags += ["--input", _arkcli_input_arg(first_frame, "first_frame")]
            if last_frame:
                flags += ["--input", _arkcli_input_arg(last_frame, "last_frame")]
            return flags
        if first_frame:
            explicit_role = os.environ.get("SEEDANCE2_FIRST_FRAME_ROLE", "").strip()
            role = explicit_role or "reference_image"
            flags += ["--input", _arkcli_input_arg(first_frame, role)]
        seen_audio: set[str] = set()
        for ref in media:
            mtype = _media_type_for(ref, default="image")
            role = {"image": "reference_image", "video": "reference_video", "audio": "reference_audio"}[mtype]
            if mtype == "audio":
                seen_audio.add(str(ref))
            flags += ["--input", _arkcli_input_arg(ref, role)]
        if voice is not None and str(voice) not in seen_audio:
            flags += ["--input", _arkcli_input_arg(voice, "reference_audio")]
        return flags
    raise ValueError(f"unknown kind: {kind}")


def _wait_and_download_arkcli(
    task_id: str,
    out_path: Path,
    *,
    model: str | None,
    timeout_s: int,
    ctx_flags: list[str] | None = None,
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + timeout_s
    poll = max(3, settings.render_poll_s())
    extra_flags = ctx_flags or []
    while time.time() < deadline:
        proc = _run_arkcli(
            ["--format", "json", *extra_flags, "gen", "get", task_id, "--save-to=", "--no-open"],
            stage="video",
            kind="arkcli_video_poll",
            model=model,
            task_id=task_id,
            timeout=90,
        )
        data = _json_stdout(proc)
        st = _status(data)
        if st in _SUCCESS_STATUSES:
            video_url = _extract_video_url(data)
            if video_url:
                http.download_file(video_url, out_path, timeout=300)
                return data
            with tempfile.TemporaryDirectory(dir=out_path.parent) as tmp:
                dl_proc = _run_arkcli(
                    ["--format", "json", *extra_flags, "gen", "get", task_id, "--save-to", tmp, "--no-open"],
                    stage="video",
                    kind="arkcli_video_download",
                    model=model,
                    task_id=task_id,
                    timeout=300,
                )
                dl_data = _json_stdout(dl_proc)
                local = dl_data.get("local_path")
                src = Path(local) if local else next(Path(tmp).glob("*.mp4"), None)
                if not src or not src.is_file():
                    raise RuntimeError(f"arkcli gen get succeeded for {task_id} without local file or output_url: {dl_data}")
                src.replace(out_path)
                return dl_data
        if st in _FAILED_STATUSES:
            st_obj = data.get("status") if isinstance(data.get("status"), dict) else {}
            reason = st_obj.get("message") or data.get("error") or json.dumps(data, ensure_ascii=False)
            raise RuntimeError(f"arkcli video task {task_id} {st}: {reason}")
        time.sleep(poll)
    raise TimeoutError(f"arkcli video task {task_id} timed out after {timeout_s}s")


class VolcArkProvider:
    provider_id = "volc_ark"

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
        if profile.transport == "ark_cli":
            return self._render_video_cli(
                profile,
                kind=kind,
                prompt=prompt,
                media=media or [],
                voice=voice,
                duration=duration,
                out_path=Path(out_path),
                extra=extra or {},
            )
        extra = extra or {}
        out_path = Path(out_path)
        model = str(extra.get("model") or effective_model_id(profile, kind))
        lo, hi = profile.seconds or (4, 30)
        task_type = str(extra.get("omni_reference_task_type") or "").strip().lower()
        clamped_dur = -1 if (int(duration) == -1 or task_type == "edit") else max(lo, min(hi, int(duration)))
        content = _build_content(kind=kind, prompt=prompt, media=media or [], voice=voice, extra=extra)
        draft_mode = bool(extra.get("draft"))

        body: dict[str, Any] = {
            "model": model,
            "content": content,
            "generate_audio": bool(extra.get("generate_audio", _bool_env("SEEDANCE2_GENERATE_AUDIO", True))),
            "duration": clamped_dur,
            "watermark": bool(extra.get("watermark", _bool_env("SEEDANCE2_WATERMARK", False))),
        }
        ratio = _resolve_seedance_ratio(
            model=model,
            kind=kind,
            media=media or [],
            voice=voice,
            extra=extra,
            raw_ratio=extra.get("ratio") or os.environ.get("SEEDANCE2_RATIO"),
        )
        if ratio:
            body["ratio"] = ratio
        resolution = "480p" if draft_mode else _normalise_resolution(extra.get("resolution") or os.environ.get("SEEDANCE2_RESOLUTION"))
        if resolution:
            body["resolution"] = resolution
        if draft_mode:
            body["draft"] = True
        if task_type:
            body["omni_reference_task_type"] = task_type
        if extra.get("camera_fixed") is not None:
            body["camera_fixed"] = bool(extra["camera_fixed"])
        if extra.get("priority") is not None:
            body["priority"] = int(extra["priority"])
        if extra.get("seed") is not None:
            body["seed"] = int(extra["seed"])
        if extra.get("return_last_frame") is not None:
            body["return_last_frame"] = bool(extra["return_last_frame"])
        elif _bool_env("SEEDANCE2_RETURN_LAST_FRAME", False):
            body["return_last_frame"] = True

        started = time.time()
        task_id = _submit(model, body, prompt_for_log=prompt)
        emit_task_event(profile.key, "video", dict(task_id=str(task_id)), dict(model=model))
        final = _wait(task_id, model, timeout_s=settings.render_timeout_s())
        video_url = _extract_video_url(final)
        if not video_url:
            raise RuntimeError(f"task {task_id} returned no video_url: {final}")
        http.download_file(video_url, out_path, timeout=300)
        elapsed = time.time() - started
        return {
            "video_path": str(out_path),
            "model": model,
            "elapsed_s": round(elapsed, 2),
            "task_id": task_id,
            "last_frame_url": _extract_last_frame_url(final),
        }

    def _render_video_cli(
        self,
        profile: ModelProfile,
        *,
        kind: str,
        prompt: str,
        media: list[Any],
        voice: Any,
        duration: int,
        out_path: Path,
        extra: dict[str, Any],
    ) -> dict[str, Any]:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        model = str(extra.get("model") or effective_model_id(profile, kind))
        lo, hi = profile.seconds or (4, 30)
        task_type = str(extra.get("omni_reference_task_type") or "").strip().lower()
        clamped_dur = -1 if (int(duration) == -1 or task_type == "edit") else max(lo, min(hi, int(duration)))
        draft_mode = bool(extra.get("draft"))
        ctx_flags = _arkcli_context_flags(extra)

        args: list[str] = [
            "--format",
            "json",
            *ctx_flags,
            "+gen",
            "--model",
            model,
            "--modality",
            "video",
            "--duration",
            str(clamped_dur),
        ]
        ratio = _resolve_seedance_ratio(
            model=model,
            kind=kind,
            media=media,
            voice=voice,
            extra=extra,
            raw_ratio=extra.get("ratio") or os.environ.get("SEEDANCE2_RATIO"),
        )
        if ratio:
            args += ["--ratio", ratio]
        resolution = "480p" if draft_mode else _normalise_resolution(extra.get("resolution") or os.environ.get("SEEDANCE2_RESOLUTION"))
        if resolution:
            args += ["--resolution", resolution]
        if draft_mode:
            args.append("--draft=true")
        if task_type:
            args += ["--param", f"omni_reference_task_type={task_type}"]
        if extra.get("camera_fixed") is not None:
            args.append(f"--camera-fixed={'true' if extra['camera_fixed'] else 'false'}")
        if extra.get("priority") is not None:
            args += ["--priority", str(int(extra["priority"]))]
        if extra.get("seed") is not None:
            args += ["--seed", str(int(extra["seed"]))]
        watermark = bool(extra.get("watermark", _bool_env("SEEDANCE2_WATERMARK", False)))
        args.append(f"--watermark={'true' if watermark else 'false'}")
        gen_audio = bool(extra.get("generate_audio", _bool_env("SEEDANCE2_GENERATE_AUDIO", True)))
        args.append(f"--generate-audio={'true' if gen_audio else 'false'}")
        if extra.get("return_last_frame") or _bool_env("SEEDANCE2_RETURN_LAST_FRAME", False):
            args.append("--return-last-frame")
        args.extend(_build_arkcli_video_inputs(kind=kind, media=media, voice=voice, extra=extra))
        args += ["--save-to=", "--no-open", prompt]

        started = time.time()
        proc = _run_arkcli(args, stage="video", kind="arkcli_video_submit", model=model, timeout=180)
        data = _json_stdout(proc)
        task_id = _extract_task_id(data)
        if not task_id:
            raise RuntimeError(f"arkcli +gen video returned no task_id: {data}")
        private = bool(extra.get("api_key"))
        emit_task_event(
            profile.key,
            "video",
            dict(task_id=str(task_id)),
            dict(model=model, profile=extra.get("profile"), base_url=None if private else extra.get("base_url")),
        )
        final = _wait_and_download_arkcli(
            str(task_id),
            out_path,
            model=model,
            timeout_s=settings.render_timeout_s(),
            ctx_flags=ctx_flags,
        )
        elapsed = time.time() - started
        if not out_path.is_file():
            raise RuntimeError(f"arkcli finished task {task_id} without video at {out_path}")
        return {
            "video_path": str(out_path),
            "model": str(final.get("model") or model),
            "elapsed_s": round(elapsed, 2),
            "task_id": str(task_id),
            "last_frame_url": _extract_last_frame_url(final),
        }

    def collect_video(
        self,
        profile: ModelProfile,
        task_id: str,
        out_path: Path,
        details: dict[str, Any],
    ) -> None:
        if profile.transport == "ark_cli":
            ctx_flags = _arkcli_context_flags(details)
            _wait_and_download_arkcli(
                task_id,
                out_path,
                model=details.get("model"),
                timeout_s=settings.render_timeout_s(),
                ctx_flags=ctx_flags,
            )
            return
        url = _extract_video_url(_wait(task_id, details["model"], timeout_s=settings.render_timeout_s()))
        if not url:
            raise ValueError("Remote video not ready")
        http.download_file(url, out_path, timeout=300)

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if profile.transport != "ark_cli":
            raise ValueError(f"VolcArkProvider ({profile.transport}) does not support stage {stage}")

        ctx_flags = _arkcli_context_flags(payload)

        if stage in ("image", "edit"):
            target_dir = Path(payload["directory"])
            target_dir.mkdir(parents=True, exist_ok=True)
            prefix = str(payload["name"])
            model = str(payload.get("model") or effective_model_id(profile))
            raw_size = str(payload.get("size") or "").strip()
            resolved_size = _ARKCLI_SEEDREAM_SIZES.get(raw_size, raw_size if "x" in raw_size.lower() else "")

            with tempfile.TemporaryDirectory(dir=target_dir) as tmp:
                args = ["--format", "json", *ctx_flags, "+gen", "--model", model, "--modality", "image"]
                if resolved_size:
                    args += ["--size", resolved_size]
                img_watermark = bool(payload.get("watermark", False))
                args.append(f"--watermark={'true' if img_watermark else 'false'}")
                for img in payload.get("images") or []:
                    args += ["--input", _arkcli_input_arg(img)]
                args += ["--save-to", tmp, "--no-gallery", "--no-open", str(payload["prompt"])]
                proc = _run_arkcli(args, stage=stage, kind=f"arkcli_{stage}", model=model, timeout=300, shot_hint=prefix)
                data = _json_stdout(proc)
                local_paths = data.get("local_paths") or ([data["local_path"]] if data.get("local_path") else [])
                moved: list[str] = []
                for idx, lp in enumerate(local_paths):
                    src = Path(lp)
                    if src.is_file():
                        suffix = src.suffix.lower() if src.suffix.lower() in IMAGE_EXTS else ".png"
                        dest = target_dir / (f"{prefix}{suffix}" if idx == 0 else f"{prefix}-{idx + 1}{suffix}")
                        src.replace(dest)
                        moved.append(str(dest))
                if not moved:
                    scanned = sorted(p for p in Path(tmp).iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
                    for idx, src in enumerate(scanned):
                        dest = target_dir / (f"{prefix}{src.suffix.lower()}" if idx == 0 else f"{prefix}-{idx + 1}{src.suffix.lower()}")
                        src.replace(dest)
                        moved.append(str(dest))
                if not moved and data.get("output_url"):
                    dest = target_dir / f"{prefix}.png"
                    http.download_file(str(data["output_url"]), dest, timeout=180)
                    moved.append(str(dest))
            return {"text": proc.stdout, "files": moved}

        if stage == "speech":
            out_path = Path(payload["output"])
            out_path.parent.mkdir(parents=True, exist_ok=True)
            model = str(payload.get("model") or effective_model_id(profile))
            voice = str(payload.get("voice") or "").strip()
            rate = float(payload.get("rate", 1.0))
            rate_pct = max(-50, min(100, round((rate - 1.0) * 100)))

            with tempfile.TemporaryDirectory(dir=out_path.parent) as tmp:
                args = ["--format", "json", *ctx_flags, "+gen", "--modality", "audio", "--model", model]
                if voice and voice != "default":
                    args += ["--speaker", voice]
                if rate_pct != 0:
                    args.append(f"--speech-rate={rate_pct}")
                args += ["--save-to", tmp, "--no-open", str(payload["text"])]
                proc = _run_arkcli(args, stage="speech", kind="arkcli_speech_synthesize", model=model, timeout=300)
                data = _json_stdout(proc)
                local = data.get("local_path")
                src = Path(local) if local and Path(local).is_file() else next(
                    (p for p in sorted(Path(tmp).iterdir()) if p.is_file() and p.suffix.lower() in _AUDIO_EXTS),
                    None,
                )
                if not src:
                    raise RuntimeError(f"arkcli audio synthesis produced no audio file: {data}")
                if out_path.suffix and out_path.suffix.lower() != src.suffix.lower():
                    subprocess.run(
                        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), str(out_path)],
                        check=True,
                        capture_output=True,
                        timeout=60,
                    )
                else:
                    src.replace(out_path)
            return {"text": str(out_path)}

        if stage in ("text", "continuity", "search", "creative", "script", "storyboard"):
            raw_model = str(payload.get("model") or "").strip() or settings.arkcli_chat_model()
            args = ["--format", "json", *ctx_flags, "+chat", "--no-progress"]
            if raw_model:
                args += ["--model", raw_model]
            if payload.get("system"):
                args += ["--instructions", str(payload["system"])]
            if stage == "search":
                args += ["--tools", "web_search", "--tool-choice", "auto", str(payload["query"])]
            else:
                args.append(str(payload["prompt"]))
            proc = _run_arkcli(args, stage=stage, kind=f"arkcli_chat_{stage}", model=raw_model or None, timeout=300)
            data = _json_stdout(proc)
            content = str(data.get("content") or "")
            return {"text": content}

        if stage == "review":
            raw_model = str(payload.get("model") or "").strip() or settings.arkcli_chat_model()
            args = ["--format", "json", *ctx_flags, "+chat", "--no-progress"]
            if raw_model:
                args += ["--model", raw_model]
            if payload.get("system"):
                args += ["--instructions", str(payload["system"])]
            args += ["--input", _arkcli_input_arg(payload["video_path"])]
            for img in payload.get("images") or []:
                args += ["--input", _arkcli_input_arg(img)]
            args.append(str(payload["message"]))
            proc = _run_arkcli(
                args,
                stage="review",
                kind="arkcli_chat_review",
                model=raw_model or None,
                timeout=int(payload.get("timeout") or settings.review_timeout_s()),
                shot_hint=str(payload.get("shot_id") or ""),
            )
            data = _json_stdout(proc)
            return {"text": str(data.get("content") or proc.stdout)}

        raise ValueError(f"VolcArkProvider does not support stage {stage}")

    def discover_models(self, *, modality: str | None = None, limit: int = 6) -> dict[str, Any]:
        if not base.has_cli_binary("arkcli"):
            return {"ready": False, "error": "arkcli not installed"}
        ark_bin = find_arkcli_binary()
        env = base.env_with_binary_dir(ark_bin, _ARKCLI_AGENT_ENV)
        queries: dict[str, list[str]] = {
            "video": ["models", "search", "--modality", "video", "--size", str(limit)],
            "image": ["models", "search", "--modality", "image", "--size", str(limit)],
            "speech": ["models", "search", "--modality", "audio", "--size", str(limit)],
            "review": ["models", "search", "--multimodal", "--output-modality", "text", "--size", str(limit)],
            "text": ["models", "search", "doubao-seed", "--modality", "text", "--size", str(limit)],
        }
        norm_mod = "text" if modality in ("creative", "script", "storyboard", "continuity") else modality
        targets = [norm_mod] if norm_mod in queries else list(queries)
        out: dict[str, list[dict[str, Any]]] = {}
        for mod in targets:
            proc = subprocess.run(
                [ark_bin, "--format", "json", *queries[mod]],
                capture_output=True,
                text=True,
                timeout=20,
                env=env,
            )
            if proc.returncode != 0:
                out[mod] = [{"error": (proc.stderr or proc.stdout).strip()[-300:]}]
                continue
            try:
                items = (json.loads(proc.stdout) or {}).get("items") or []
                rows: list[dict[str, Any]] = []
                for it in items[:limit]:
                    if not isinstance(it, dict):
                        continue
                    name = it.get("name") or ""
                    ver = it.get("primary_version") or ""
                    rows.append(
                        {
                            "model": f"{name}-{ver}" if ver else name,
                            "name": name,
                            "primary_version": ver or None,
                            "lifecycle_status": it.get("lifecycle_status"),
                            "update_time": it.get("update_time"),
                        }
                    )
                out[mod] = rows
            except (json.JSONDecodeError, ValueError):
                out[mod] = [{"raw": proc.stdout[:300]}]
        return {"ready": True, "cli": "arkcli", "modalities": out}
