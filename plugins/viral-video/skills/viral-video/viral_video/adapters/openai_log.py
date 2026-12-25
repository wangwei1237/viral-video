#!/usr/bin/env python3
"""Transparent logging wrapper for `openai images ...` used by viral-video.

Invokes `openai images <args...>` without altering stdout, stderr, or exit code,
and appends one JSONL record to `$VIRAL_LOG_DIR/model_calls.jsonl` in the
same schema consumed by the built-in `build_viewer.py`.
"""
from __future__ import annotations

if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_SHOT_RE = re.compile(r"^(S\d+-\d+)(?:[^0-9A-Za-z].*)?$")


def _flag_value(args: list[str], flag: str) -> str | None:
    prefix = f"{flag}="
    for i, tok in enumerate(args):
        if tok == flag and i + 1 < len(args):
            return args[i + 1]
        if tok.startswith(prefix):
            return tok[len(prefix):]
    return None


def _log_path() -> Path:
    projects_root = Path(os.environ.get("VIRAL_PROJECTS_DIR", "./projects")).resolve()
    proj = os.environ.get("VIRAL_PROJECT")
    ep = os.environ.get("VIRAL_EPISODE")
    log_dir_env = os.environ.get("VIRAL_LOG_DIR")
    if log_dir_env:
        log_dir = Path(log_dir_env)
    elif proj and ep:
        ep_norm = ep if ep.startswith("episode-") else f"episode-{ep}"
        log_dir = projects_root / proj / ep_norm / "logs"
    else:
        log_dir = Path("logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    name = "model_calls.jsonl" if (proj and ep) else "_unattributed.jsonl"
    return log_dir / name


def _detect_subcommand(args: list[str]) -> str | None:
    for tok in args:
        if not tok.startswith("-"):
            return tok
    return None


def _detect_shot(args: list[str]) -> str | None:
    env_shot = os.environ.get("VIRAL_SHOT")
    if env_shot:
        return env_shot
    name = _flag_value(args, "--name")
    if name:
        stem = Path(name).stem
        m = _SHOT_RE.match(stem)
        if m:
            return m.group(1)
    return None


def main() -> int:
    img_args = sys.argv[1:]
    cmd = ["openai", "images", *img_args]
    ts_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + (
        f"{dt.datetime.now(dt.timezone.utc).microsecond // 1000:03d}Z"
    )
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    duration_ms = int((time.monotonic() - t0) * 1000)

    if proc.stdout:
        sys.stdout.write(proc.stdout)
        sys.stdout.flush()
    if proc.stderr:
        sys.stderr.write(proc.stderr)
        sys.stderr.flush()

    sub = _detect_subcommand(img_args)
    kind = f"openai_image_{sub}" if sub else "openai_image"
    shot = _detect_shot(img_args)
    model = _flag_value(img_args, "--model") or "cli-default-unreported"
    attempt_raw = os.environ.get("VIRAL_ATTEMPT", "")

    record = {
        "ts": ts_iso,
        "project": os.environ.get("VIRAL_PROJECT"),
        "episode": os.environ.get("VIRAL_EPISODE"),
        "shot": shot,
        "phase": os.environ.get("VIRAL_PHASE") or "image",
        "attempt": int(attempt_raw) if attempt_raw.isdigit() else None,
        "kind": kind,
        "cmd": cmd,
        "model": model,
        "duration_ms": duration_ms,
        "exit_code": int(proc.returncode),
        "stdout_excerpt": (proc.stdout or "")[:4096],
        "stderr_excerpt": (proc.stderr or "")[:2048],
    }
    try:
        with _log_path().open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"openai_log.py warning: failed to append log: {exc}", file=sys.stderr)

    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
