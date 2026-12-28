"""Unified secret-redacted `model_calls.jsonl` telemetry writer for all providers."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

_MAX_STR = 8000
_LOG_THREAD_LOCK = threading.Lock()
_SECRET_KEYS = frozenset({"authorization", "api_key", "apikey", "token", "access_token", "secret"})
_SECRET_FLAGS = frozenset({"--api-key", "--apikey", "--token", "--access-token", "--secret"})
_SHOT_RE = re.compile(r"^(S\d+-\d+)(?:[^0-9A-Za-z].*)?$")


def redact_argv(argv: list[str]) -> list[str]:
    """Redact secret CLI flag values (e.g. `--api-key sk-...` or `--api-key=sk-...`)."""
    out: list[str] = []
    redact_next = False
    for tok in argv:
        s = str(tok)
        if redact_next:
            out.append("<redacted>")
            redact_next = False
            continue
        low = s.lower()
        if low in _SECRET_FLAGS:
            out.append(s)
            redact_next = True
            continue
        matched_eq = next((f for f in _SECRET_FLAGS if low.startswith(f + "=")), None)
        if matched_eq:
            out.append(s[: len(matched_eq) + 1] + "<redacted>")
            continue
        out.append(s)
    return out


def _sanitize(obj: Any, *, depth: int = 0) -> Any:
    if depth > 8:
        return "<truncated:depth>"
    if isinstance(obj, dict):
        return {
            k: ("<redacted>" if isinstance(k, str) and k.lower() in _SECRET_KEYS else _sanitize(v, depth=depth + 1))
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v, depth=depth + 1) for v in obj]
    if isinstance(obj, str) and len(obj) > _MAX_STR:
        return obj[:_MAX_STR] + f"...<+{len(obj) - _MAX_STR} chars>"
    return obj


def _resolve_log_target() -> Path | None:
    log_dir_env = os.environ.get("VIRAL_LOG_DIR")
    proj = os.environ.get("VIRAL_PROJECT")
    ep = os.environ.get("VIRAL_EPISODE")
    if log_dir_env:
        log_dir = Path(log_dir_env)
    elif proj and ep:
        ep_norm = ep if ep.startswith("episode-") else f"episode-{ep}"
        log_dir = Path(os.environ.get("VIRAL_PROJECTS_DIR", "./projects")).resolve() / proj / ep_norm / "logs"
    elif proj:
        log_dir = Path(os.environ.get("VIRAL_PROJECTS_DIR", "./projects")).resolve() / proj / "logs"
    else:
        return None
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / ("model_calls.jsonl" if (proj and ep) else "_unattributed.jsonl")


def infer_shot_id(hint: str | None = None) -> str | None:
    env_shot = os.environ.get("VIRAL_SHOT")
    if env_shot:
        return env_shot
    if hint:
        m = _SHOT_RE.match(Path(hint).stem)
        if m:
            return m.group(1)
    return None


def log_model_call(
    *,
    provider: str,
    transport: str,
    stage: str,
    kind: str,
    model: str | None = None,
    duration_ms: float | None = None,
    endpoint: str | None = None,
    cmd: list[str] | None = None,
    exit_code: int | None = None,
    task_id: str | None = None,
    request: Any = None,
    response: Any = None,
    stdout: str | None = None,
    stderr: str | None = None,
    error: str | None = None,
    shot_hint: str | None = None,
    usage: dict[str, Any] | None = None,
) -> None:
    try:
        target = _resolve_log_target()
        if target is None:
            return
        now = dt.datetime.now(dt.timezone.utc)
        ts_iso = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
        attempt_raw = os.environ.get("VIRAL_ATTEMPT", "")
        attempt = int(attempt_raw) if attempt_raw.isdigit() else None
        shot_id = infer_shot_id(shot_hint)
        record: dict[str, Any] = {
            "ts": ts_iso,
            "kind": kind,
            "stage": stage,
            "provider": provider,
            "transport": transport,
            "model": model,
            "project": os.environ.get("VIRAL_PROJECT"),
            "episode": os.environ.get("VIRAL_EPISODE"),
            "shot": shot_id,
            "shot_id": shot_id,
            "phase": os.environ.get("VIRAL_PHASE") or stage,
            "attempt": attempt,
            "version": attempt,
            "duration_ms": round(duration_ms, 2) if duration_ms is not None else None,
        }
        if task_id is not None:
            record["task_id"] = task_id
        if endpoint is not None:
            record["endpoint"] = endpoint
        if cmd is not None:
            record["cmd"] = redact_argv(cmd)
        if exit_code is not None:
            record["exit_code"] = exit_code
        if request is not None:
            record["request"] = _sanitize(request)
        if response is not None:
            record["response"] = _sanitize(response)
        if stdout is not None:
            record["stdout_excerpt"] = stdout[:4096]
        if stderr is not None:
            record["stderr_excerpt"] = stderr[:2048]
        if error is not None:
            record["error"] = error
        if usage is not None:
            record["usage"] = _sanitize(usage)
        line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        with _LOG_THREAD_LOCK:
            with target.open("a", encoding="utf-8") as fh:
                if fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                try:
                    fh.write(line)
                    fh.flush()
                finally:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        return
