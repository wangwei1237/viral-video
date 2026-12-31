"""Alibaba Cloud Bailian / DashScope unified provider (`bl` CLI + DashScope async HTTP)."""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from viral_video.adapters.models.catalog import ModelProfile, effective_model_id
from viral_video.adapters.providers import base, http, telemetry
from viral_video.core import settings
from viral_video.ports.contracts import emit_task_event

_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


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


def find_bl_binary() -> str:
    return base.find_cli_binary("bl", install_hint="npm install -g bailian-cli")


def _run_bl(
    args: list[str],
    *,
    stage: str,
    kind: str,
    model: str | None = None,
    timeout: int = 300,
    shot_hint: str | None = None,
    usage: dict[str, Any] | None = None,
) -> subprocess.CompletedProcess:
    bl_bin = find_bl_binary()
    cmd = [bl_bin, *args]
    bl_dir = str(Path(bl_bin).parent)
    env = dict(os.environ)
    path_parts = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    if bl_dir not in path_parts:
        env["PATH"] = os.pathsep.join([bl_dir, *path_parts])

    inferred_model = model
    if not inferred_model and "--model" in args:
        idx = args.index("--model")
        if idx + 1 < len(args):
            inferred_model = args[idx + 1]

    max_attempts = 3 if kind in ("bl_video_poll", "bl_video_download") else 1
    last_err: RuntimeError | None = None
    for attempt in range(max_attempts):
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(settings.SKILL_ROOT), env=env)
        elapsed_ms = (time.monotonic() - t0) * 1000
        telemetry.log_model_call(
            provider="bailian",
            transport="bl_cli",
            stage=stage,
            kind=kind,
            model=inferred_model,
            duration_ms=elapsed_ms,
            cmd=["bl", *args],
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            error=None if proc.returncode == 0 else (proc.stderr or "")[-500:],
            shot_hint=shot_hint,
            usage=usage if proc.returncode == 0 else None,
        )
        if proc.returncode == 0:
            return proc
        err = RuntimeError(f"bl exited {proc.returncode}\nCMD: bl {' '.join(args)}\nSTDERR:\n{(proc.stderr or '')[-2000:]}")
        if attempt + 1 < max_attempts and _is_transient(proc.stderr or ""):
            backoff = 2**attempt
            print(f"bl transient error (attempt {attempt + 1}/{max_attempts}), retrying in {backoff}s", file=sys.stderr)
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
            f"bl returned non-JSON stdout\nSTDOUT:\n{(proc.stdout or '')[-2000:]}\nSTDERR:\n{(proc.stderr or '')[-2000:]}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"bl returned unexpected JSON: {data!r}")
    return data


def _dashscope_base_url() -> str:
    return os.environ.get("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com").rstrip("/")


def _dashscope_api_key() -> str:
    key = os.environ.get("DASHSCOPE_API_KEY") or os.environ.get("BAILIAN_API_KEY")
    if not key:
        raise RuntimeError("DASHSCOPE_API_KEY (or BAILIAN_API_KEY) not set — Bailian HTTP transport needs it.")
    return key


def _dashscope_request(
    method: str,
    endpoint: str,
    *,
    stage: str,
    kind: str,
    model: str | None,
    headers: dict[str, str],
    body: dict[str, Any] | None = None,
    task_id: str | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    t0 = time.monotonic()
    max_attempts = 3 if method.upper() == "GET" and kind == "video_poll" else 1
    status, raw = http.request_json(method, endpoint, headers=headers, body=body, timeout=timeout, max_attempts=max_attempts)
    elapsed_ms = (time.monotonic() - t0) * 1000
    ok = 200 <= status < 300 and isinstance(raw, dict)
    resolved_tid = task_id
    if not resolved_tid and isinstance(raw, dict):
        out_obj = raw.get("output")
        if isinstance(out_obj, dict) and out_obj.get("task_id"):
            resolved_tid = str(out_obj["task_id"])
    telemetry.log_model_call(
        provider="bailian",
        transport="dashscope_http",
        stage=stage,
        kind=kind,
        model=model,
        duration_ms=elapsed_ms,
        endpoint=endpoint,
        task_id=resolved_tid,
        request=body,
        response=raw,
        error=None if ok else f"HTTP {status}",
    )
    return http.ensure_ok(status, raw, context="DashScope")


def _upload_oss(local_path: Path | str, model: str) -> str:
    raw = str(local_path)
    if raw.startswith(("http://", "https://", "oss://")):
        return raw
    proc = _run_bl(
        ["--output", "json", "file", "upload", "--file", raw, "--model", model],
        stage="video",
        kind="bl_file_upload",
        model=model,
        timeout=180,
    )
    data = _json_stdout(proc)
    url = data.get("url") or data.get("file_url")
    if not url:
        raise RuntimeError(f"no url in bl upload response: {data}")
    return str(url)


def _wait_and_download_cli(
    task_id: str,
    out_path: Path,
    *,
    timeout_s: int,
    base_url: str | None = None,
    config: str | None = None,
) -> None:
    deadline = time.time() + timeout_s
    poll_s = settings.render_poll_s()
    follow_up_flags: list[str] = []
    if base_url:
        follow_up_flags += ["--base-url", str(base_url)]
    if config:
        follow_up_flags += ["--config", str(config)]

    while True:
        if time.time() > deadline:
            raise RuntimeError(f"video task {task_id} timed out after {timeout_s}s")
        proc = _run_bl(
            ["--output", "json", "video", "task", "get", "--task-id", task_id, *follow_up_flags],
            stage="video",
            kind="bl_video_poll",
            timeout=60,
        )
        data = _json_stdout(proc)
        output_obj = data.get("output") if isinstance(data.get("output"), dict) else {}
        status = str(
            data.get("task_status")
            or data.get("status")
            or output_obj.get("task_status")
            or output_obj.get("status")
            or ""
        ).upper()
        if status in {"SUCCEEDED", "SUCCESS", "FINISHED", "COMPLETED"}:
            break
        if status in {"FAILED", "FAILURE", "CANCELED", "CANCELLED"}:
            raise RuntimeError(f"video task {task_id} failed: {json.dumps(data, ensure_ascii=False)}")
        time.sleep(max(3, poll_s))

    _run_bl(
        ["--output", "json", "video", "download", "--task-id", task_id, "--out", str(out_path), *follow_up_flags],
        stage="video",
        kind="bl_video_download",
        timeout=300,
    )


def _submit_http_video(model: str, body: dict[str, Any]) -> str:
    endpoint = f"{_dashscope_base_url()}/api/v1/services/aigc/video-generation/video-synthesis"
    headers = {
        "Authorization": f"Bearer {_dashscope_api_key()}",
        "X-DashScope-Async": "enable",
        "X-DashScope-OssResourceResolve": "enable",
        "Content-Type": "application/json",
    }
    payload = {"model": model, "input": body.get("input", {}), "parameters": body.get("parameters", {})}
    data = _dashscope_request("POST", endpoint, stage="video", kind="video_submit", model=model, headers=headers, body=payload, timeout=60)
    task_id = (data.get("output") or {}).get("task_id")
    if not task_id:
        raise RuntimeError(f"DashScope submit returned no task_id: {data}")
    return str(task_id)


def _wait_http_video(task_id: str, *, model: str | None = None, timeout_s: int = 900) -> str:
    endpoint = f"{_dashscope_base_url()}/api/v1/tasks/{task_id}"
    headers = {"Authorization": f"Bearer {_dashscope_api_key()}"}
    deadline = time.time() + timeout_s
    poll = 5
    while time.time() < deadline:
        data = _dashscope_request("GET", endpoint, stage="video", kind="video_poll", model=model, headers=headers, task_id=task_id, timeout=30)
        out_obj = data.get("output") or {}
        task_status = out_obj.get("task_status")
        if task_status == "SUCCEEDED":
            return str(out_obj["video_url"])
        if task_status in ("FAILED", "CANCELED", "UNKNOWN"):
            raise RuntimeError(f"task {task_id} {task_status}: {data}")
        time.sleep(poll)
        poll = min(poll + 2, 15)
    raise RuntimeError(f"task {task_id} timed out after {timeout_s}s")


class BailianProvider:
    provider_id = "bailian"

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
        if profile.transport == "dashscope_http":
            return self._render_video_http(
                profile,
                kind=kind,
                prompt=prompt,
                media=media or [],
                voice=voice,
                duration=duration,
                out_path=Path(out_path),
                extra=extra or {},
            )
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

    def collect_video(
        self,
        profile: ModelProfile,
        task_id: str,
        out_path: Path,
        details: dict[str, Any],
    ) -> None:
        if profile.transport == "dashscope_http":
            video_url = _wait_http_video(task_id, model=details.get("model"), timeout_s=settings.render_timeout_s())
            http.download_file(video_url, out_path, timeout=300)
            return
        if details.get("manual"):
            raise ValueError("Private profile required. Verify task in CLI before resolve-task.")
        _wait_and_download_cli(task_id, out_path, timeout_s=settings.render_timeout_s(), base_url=details.get("base_url"))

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
        explicit_model = extra.get("model") or effective_model_id(profile, kind)
        lo, hi = profile.seconds or (2, 45)
        clamped_dur = -1 if int(duration) == -1 else max(lo, min(hi, int(duration)))

        first_frame = extra.get("first_frame_url")
        last_frame = extra.get("last_frame_url")
        images = [m for m in media if _media_modality(m) == "image"]
        ref_videos = [m for m in media if _media_modality(m) == "video"]
        ref_audios: list[Any] = []
        seen_audio: set[str] = set()
        for a in ([voice] if voice is not None else []) + [m for m in media if _media_modality(m) == "audio"]:
            key = str(a)
            if key not in seen_audio:
                seen_audio.add(key)
                ref_audios.append(a)

        args: list[str] = ["--output", "json"]
        if kind == "t2v":
            args += ["video", "generate", "--prompt", prompt, "--duration", str(clamped_dur)]
        elif kind == "i2v":
            first = first_frame or (images[0] if images else None)
            if not first:
                raise ValueError("i2v requires at least one image media (first frame)")
            args += ["video", "generate", "--prompt", prompt, "--image", str(first), "--duration", str(clamped_dur)]
            if last_frame:
                args += ["--last-frame", str(last_frame)]
        elif kind == "r2v":
            if first_frame and not images and not ref_videos and not ref_audios:
                args += ["video", "generate", "--prompt", prompt, "--image", str(first_frame), "--duration", str(clamped_dur)]
                if last_frame:
                    args += ["--last-frame", str(last_frame)]
            else:
                all_images: list[Any] = []
                seen_img: set[str] = set()
                for img_item in ([first_frame] if first_frame else []) + images:
                    k_img = str(img_item)
                    if k_img not in seen_img:
                        seen_img.add(k_img)
                        all_images.append(img_item)
                lim = profile.limits
                if (
                    (lim.images is not None and len(all_images) > lim.images)
                    or (lim.videos is not None and len(ref_videos) > lim.videos)
                    or (lim.audios is not None and len(ref_audios) > lim.audios)
                ):
                    raise ValueError(
                        f"{profile.key} reference limit exceeded ({lim.images} images, {lim.videos} videos, {lim.audios} audio clips)"
                    )
                args += ["video", "ref", "--prompt", prompt, "--duration", str(clamped_dur)]
                for m in all_images:
                    args += ["--image", str(m)]
                for v in ref_videos:
                    args += ["--ref-video", str(v)]
                img_cap = len(all_images)
                vid_cap = len(ref_videos)
                for a in ref_audios:
                    if img_cap > 0:
                        args += ["--image-voice", str(a)]
                        img_cap -= 1
                    elif vid_cap > 0:
                        args += ["--video-voice", str(a)]
                        vid_cap -= 1
                    elif lim.pair_voice:
                        raise ValueError("Too many reference voices for the supplied images and videos")
        else:
            raise ValueError(f"unknown kind: {kind}")

        args += ["--async", "--watermark", "true" if extra.get("watermark") else "false"]
        if (
            extra.get("negative_prompt")
            and "negative_prompt" in profile.features
            and args[2:4] == ["video", "generate"]
        ):
            args += ["--negative-prompt", str(extra["negative_prompt"])]
        skip_t2v_res = kind == "t2v" and explicit_model is not None and str(explicit_model).startswith("happyhorse-1.0")
        if extra.get("resolution") and not skip_t2v_res:
            res = str(extra["resolution"]).strip()
            if len(res) >= 2 and res[-1] in ("p", "P") and res[:-1].isdigit():
                res = res[:-1] + "P"
            if res:
                args += ["--resolution", res]
        if extra.get("ratio"):
            args += ["--ratio", str(extra["ratio"])]
        is_happywan = not explicit_model or str(explicit_model).lower().startswith("happywan")
        if extra.get("seed") is not None:
            if is_happywan:
                print("bl: happywan does not support --seed; omitting seed flag", file=sys.stderr)
            else:
                args += ["--seed", str(extra["seed"])]
        if explicit_model:
            args += ["--model", str(explicit_model)]
        if extra.get("base_url"):
            args += ["--base-url", str(extra["base_url"])]
        if extra.get("config"):
            args += ["--config", str(extra["config"])]

        started = time.time()
        vid_usage = {
            "video_seconds": max(0, clamped_dur),
            "resolution": str(extra.get("resolution") or "720P").upper(),
            "ref_images": len(images),
            "ref_videos": len(ref_videos),
        }
        proc = _run_bl(
            args,
            stage="video",
            kind="video_submit",
            model=str(explicit_model) if explicit_model else None,
            timeout=120,
            usage=vid_usage,
        )
        data = _json_stdout(proc)
        output_obj = data.get("output") if isinstance(data.get("output"), dict) else {}
        task_id = data.get("task_id") or output_obj.get("task_id")
        if not task_id:
            raise RuntimeError(f"bl async submit returned no task_id\nSTDOUT:\n{(proc.stdout or '')[-2000:]}")

        follow_base_url = data.get("base_url") or extra.get("base_url")
        follow_config = data.get("config") or extra.get("config")
        parsed = urlsplit(str(follow_base_url or ""))
        private = bool(follow_config or parsed.query or parsed.username or parsed.password)
        emit_task_event(profile.key, "video", dict(task_id=str(task_id)), dict(manual=private, base_url=None if private else follow_base_url))
        _wait_and_download_cli(
            str(task_id),
            out_path,
            timeout_s=settings.render_timeout_s(),
            base_url=str(follow_base_url) if follow_base_url else None,
            config=str(follow_config) if follow_config else None,
        )
        elapsed = time.time() - started
        if not out_path.exists():
            raise RuntimeError(f"bl returned exit 0 but no video at {out_path}")

        model_out = str(data.get("model") or explicit_model or profile.key)
        return {
            "video_path": str(out_path),
            "model": model_out,
            "elapsed_s": round(elapsed, 2),
            "task_id": str(task_id),
        }

    def _render_video_http(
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
        model = str(extra.get("model") or effective_model_id(profile, kind))
        lo, hi = profile.seconds or (2, 15)
        clamped_dur = max(lo, min(hi, int(duration)))

        media_urls = [_upload_oss(m, model) for m in media]
        voice_url = _upload_oss(voice, model) if voice else None
        local_extra = dict(extra)
        if local_extra.get("first_frame_url") and Path(local_extra["first_frame_url"]).exists():
            local_extra["first_frame_url"] = _upload_oss(Path(local_extra["first_frame_url"]), model)

        parameters: dict[str, Any] = {"duration": clamped_dur}
        for k in ("resolution", "ratio"):
            if k in local_extra:
                parameters[k] = local_extra[k]
        if local_extra.get("seed") is not None:
            parameters["seed"] = int(local_extra["seed"])
        if local_extra.get("negative_prompt"):
            parameters["negative_prompt"] = local_extra["negative_prompt"]
        if local_extra.get("prompt_extend") is not None:
            parameters["prompt_extend"] = bool(local_extra["prompt_extend"])

        input_block: dict[str, Any] = {"prompt": prompt}
        if kind == "i2v":
            if not media_urls and not local_extra.get("first_frame_url"):
                raise ValueError("i2v requires media[0] = first frame")
            input_block["img_url"] = local_extra.get("first_frame_url") or media_urls[0]
        elif kind == "r2v":
            media_objs: list[dict[str, Any]] = []
            for i, u in enumerate(media_urls):
                obj: dict[str, Any] = {"type": "reference_image", "url": u}
                if voice_url and i == 0:
                    obj["reference_voice"] = voice_url
                media_objs.append(obj)
            if local_extra.get("first_frame_url"):
                media_objs.insert(0, {"type": "first_frame", "url": local_extra["first_frame_url"]})
            input_block["media"] = media_objs
        elif kind != "t2v":
            raise ValueError(f"unknown kind: {kind}")

        started = time.time()
        task_id = _submit_http_video(model, {"input": input_block, "parameters": parameters})
        emit_task_event(profile.key, "video", dict(task_id=str(task_id)), dict(model=model))
        video_url = _wait_http_video(task_id, model=model, timeout_s=settings.render_timeout_s())
        http.download_file(video_url, out_path, timeout=300)
        elapsed = time.time() - started
        return {
            "video_path": str(out_path),
            "model": model,
            "elapsed_s": round(elapsed, 2),
            "task_id": task_id,
        }

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if stage == "speech" and profile.transport == "dashscope_http":
            raw_model = str(payload.get("model") or "")
            if raw_model and not raw_model.startswith("qwen"):
                raise ValueError("Incompatible Qwen speech model")
            model = raw_model or effective_model_id(profile)
            endpoint = f"{_dashscope_base_url()}/api/v1/services/aigc/multimodal-generation/generation"
            headers = {"Authorization": f"Bearer {_dashscope_api_key()}", "Content-Type": "application/json"}
            body: dict[str, Any] = {"model": model, "input": {"text": str(payload["text"]), "voice": str(payload["voice"])}}
            lang = str(payload.get("language") or "Auto")
            if lang != "Auto":
                body["input"]["language"] = lang
            data = _dashscope_request("POST", endpoint, stage="speech", kind="qwen_tts_synth", model=model, headers=headers, body=body, timeout=120)
            audio_url = ((data.get("output") or {}).get("audio") or {}).get("url")
            if not audio_url:
                raise RuntimeError(f"qwen-tts returned no audio url: {data}")
            out_path = Path(payload["output"])
            http.download_file(str(audio_url), out_path, timeout=120)
            return {"text": str(out_path)}

        if stage == "speech" and profile.transport == "bl_cli":
            args = [
                "speech",
                "synthesize",
                "--text",
                str(payload["text"]),
                "--voice",
                str(payload["voice"]),
                "--rate",
                str(payload.get("rate", 1)),
                "--out",
                str(payload["output"]),
            ]
            model = str(payload.get("model") or effective_model_id(profile))
            if model:
                args += ["--model", model]
            for opt_key, flag in (
                ("language", "--language"),
                ("instruction", "--instruction"),
                ("base_url", "--base-url"),
                ("config", "--config"),
            ):
                if payload.get(opt_key):
                    args += [flag, str(payload[opt_key])]
            proc = _run_bl(
                args,
                stage="speech",
                kind="bl_speech_synthesize",
                model=model or None,
                timeout=300,
                usage={"chars": len(str(payload["text"]))},
            )
            return {"text": proc.stdout}

        if stage in ("image", "edit") and profile.transport == "bl_cli":
            ref_images = list(payload.get("images") or [])
            max_imgs = profile.limits.images
            if max_imgs is not None and len(ref_images) > max_imgs:
                raise ValueError(f"{profile.key} accepts up to {max_imgs} reference images")
            sub = "edit" if stage == "edit" else "generate"
            args = [
                "image",
                sub,
                "--out-dir",
                str(payload["directory"]),
                "--out-prefix",
                str(payload["name"]),
                "--watermark",
                "true" if payload.get("watermark") else "false",
            ]
            for img in ref_images:
                args += ["--image", str(img)]
            model = str(payload.get("model") or effective_model_id(profile))
            if model:
                args += ["--model", model]
            for opt in ("size", "prompt"):
                if payload.get(opt):
                    args += ["--" + opt, str(payload[opt])]
            for opt_key, flag in (
                ("seed", "--seed"),
                ("negative_prompt", "--negative-prompt"),
                ("base_url", "--base-url"),
                ("config", "--config"),
            ):
                if payload.get(opt_key) is not None and str(payload.get(opt_key)) != "":
                    args += [flag, str(payload[opt_key])]
            proc = _run_bl(
                args,
                stage=stage,
                kind=f"bl_image_{sub}",
                model=model or None,
                timeout=300,
                shot_hint=str(payload.get("name") or ""),
                usage={"images": 1, "size": str(payload.get("size") or "auto"), "ref_images": len(ref_images)},
            )
            return {"text": proc.stdout}

        if stage == "asr" and profile.transport == "bl_cli":
            model = str(payload.get("model") or effective_model_id(profile))
            args = ["--output", "json", "speech", "recognize", "--url", str(payload["input"])]
            if model:
                args += ["--model", model]
            if payload.get("language"):
                args += ["--language", str(payload["language"])]
            proc = _run_bl(args, stage="asr", kind="bl_speech_recognize", model=model or None, timeout=300)
            data = _json_stdout(proc)
            text = data.get("text") or data.get("transcript") or proc.stdout
            return {"text": str(text)}

        if stage in ("continuity", "text", "creative", "script", "storyboard") and profile.transport == "bl_cli":
            model = str(payload.get("model") or effective_model_id(profile))
            args = ["text", "chat", "--model", model, "--message", str(payload["prompt"]), "--no-stream"]
            if payload.get("system"):
                args += ["--system", str(payload["system"])]
            if payload.get("max_tokens") is not None:
                args += ["--max-tokens", str(int(payload["max_tokens"]))]
            if payload.get("temperature") is not None:
                args += ["--temperature", str(payload["temperature"])]
            proc = _run_bl(args, stage=stage, kind="bl_text_chat", model=model, timeout=300)
            return {"text": proc.stdout}

        if stage == "review" and profile.transport == "bl_cli":
            args = ["omni"]
            model = str(payload.get("model") or effective_model_id(profile)).strip() or None
            if model:
                args += ["--model", model]
            if payload.get("system"):
                args += ["--system", str(payload["system"])]
            args += ["--message", str(payload["message"]), "--video", str(payload["video_path"])]
            for img in payload.get("images") or []:
                args += ["--image", str(img)]
            args += ["--text-only", "--output", "json"]
            proc = _run_bl(
                args,
                stage="review",
                kind="bl_omni_review",
                model=model,
                timeout=int(payload.get("timeout") or settings.review_timeout_s()),
                shot_hint=str(payload.get("shot_id") or ""),
            )
            return {"text": proc.stdout}

        raise ValueError(f"BailianProvider does not support {stage} over {profile.transport}")

    def discover_models(self, *, modality: str | None = None, limit: int = 6) -> dict[str, Any]:
        if not base.has_cli_binary("bl"):
            return {"ready": False, "error": "bl CLI not installed"}
        bl_bin = find_bl_binary()
        env = base.env_with_binary_dir(bl_bin)
        cap_map = {
            "video": "VG",
            "image": "IG",
            "speech": "TTS",
            "asr": "ASR",
            "review": "VU",
            "text": "TG",
        }
        norm_mod = "text" if modality in ("creative", "script", "storyboard", "continuity") else modality
        targets = [norm_mod] if norm_mod in cap_map else list(cap_map)
        out: dict[str, list[dict[str, Any]]] = {}
        for mod in targets:
            cap = cap_map[mod]
            proc = subprocess.run(
                [bl_bin, "model", "list", "--capability", cap, "--page-size", str(limit), "--output", "json"],
                capture_output=True,
                text=True,
                timeout=20,
                env=env,
            )
            if proc.returncode != 0:
                out[mod] = [{"error": (proc.stderr or proc.stdout).strip()[-300:]}]
                continue
            try:
                data = json.loads(proc.stdout)
                items = data.get("items") or data.get("models") or []
                out[mod] = [
                    {"model": it.get("model"), "name": it.get("name"), "capabilities": it.get("capabilities")}
                    for it in items[:limit]
                    if isinstance(it, dict)
                ]
            except (json.JSONDecodeError, ValueError):
                out[mod] = [{"raw": proc.stdout[:300]}]
        return {"ready": True, "cli": "bl", "modalities": out}
