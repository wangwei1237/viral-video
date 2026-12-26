"""Volcengine Ark v3 unified async HTTP provider."""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

from viral_video.adapters.models.catalog import ModelProfile, effective_model_id
from viral_video.adapters.providers import http, telemetry
from viral_video.core import settings
from viral_video.ports.contracts import emit_task_event

_REMOTE_PREFIXES = ("http://", "https://", "asset://", "data:")
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
_SUCCESS_STATUSES = {"succeeded", "success", "completed"}
_FAILED_STATUSES = {"failed", "canceled", "cancelled", "expired"}


def _ark_base() -> str:
    return (
        os.environ.get("ARK_BASE_URL")
        or os.environ.get("SEEDANCE2_BASE_URL")
        or "https://ark.cn-beijing.volces.com/api/v3"
    ).rstrip("/")


def _api_key() -> str:
    key = os.environ.get("ARK_API_KEY") or os.environ.get("VOLCENGINE_API_KEY")
    if not key:
        raise RuntimeError("ARK_API_KEY is not set; Volcengine Ark provider needs it.")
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
    if ref.startswith(("http://", "https://")):
        return Path(urlparse(ref).path).suffix.lower()
    return ""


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
        "VolcArk only auto-embeds local image/audio files. "
        f"Upload local {expected} files to Ark assets or pass an http(s):// / asset:// URL: {path}"
    )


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
    if kind == "t2v":
        return content
    if kind == "i2v":
        ref = first_frame or (media[0] if media else None)
        if not ref:
            raise ValueError("i2v requires media[0] or --first-frame")
        content.append(_content_item("image", _ref_url(ref, expected="image"), "first_frame"))
        return content
    if kind == "r2v":
        image_items: list[dict[str, Any]] = []
        video_items: list[dict[str, Any]] = []
        audio_items: list[dict[str, Any]] = []
        if first_frame:
            role = os.environ.get("SEEDANCE2_FIRST_FRAME_ROLE", "first_frame").strip()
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
    for key in ("id", "task_id"):
        if data.get(key):
            return str(data[key])
    for key in ("output", "data"):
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
    status_code, data = http.request_json(method, endpoint, headers=_headers(), body=body, timeout=60)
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
        extra = extra or {}
        out_path = Path(out_path)
        model = str(extra.get("model") or effective_model_id(profile, kind))
        lo, hi = profile.seconds or (2, 15)
        clamped_dur = max(lo, min(hi, int(duration)))
        content = _build_content(kind=kind, prompt=prompt, media=media or [], voice=voice, extra=extra)

        body: dict[str, Any] = {
            "model": model,
            "content": content,
            "generate_audio": bool(extra.get("generate_audio", _bool_env("SEEDANCE2_GENERATE_AUDIO", True))),
            "duration": clamped_dur,
            "watermark": bool(extra.get("watermark", _bool_env("SEEDANCE2_WATERMARK", False))),
        }
        ratio = extra.get("ratio") or os.environ.get("SEEDANCE2_RATIO")
        if ratio:
            body["ratio"] = str(ratio)
        resolution = _normalise_resolution(extra.get("resolution") or os.environ.get("SEEDANCE2_RESOLUTION"))
        if resolution:
            body["resolution"] = resolution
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

    def collect_video(
        self,
        profile: ModelProfile,
        task_id: str,
        out_path: Path,
        details: dict[str, Any],
    ) -> None:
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
        raise ValueError(f"VolcArkProvider does not support stage {stage}")
