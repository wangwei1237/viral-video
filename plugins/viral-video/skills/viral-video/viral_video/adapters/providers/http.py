"""Stdlib HTTP JSON and streaming download transport (zero third-party pip dependencies)."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TRANSIENT_HTTP_STATUSES = frozenset({429, 502, 503, 504})


def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 60,
    max_attempts: int = 1,
) -> tuple[int, Any]:
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=payload, headers=req_headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = int(resp.status)
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            status = int(err.code)
            raw = err.read().decode("utf-8", errors="replace") if err.fp else str(err)
            if attempt + 1 < attempts and status in TRANSIENT_HTTP_STATUSES:
                time.sleep(2**attempt)
                continue
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 < attempts:
                time.sleep(2**attempt)
                continue
            raise
        if attempt + 1 < attempts and status in TRANSIENT_HTTP_STATUSES:
            time.sleep(2**attempt)
            continue
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {"text": raw[:4000]}
        return status, data
    raise RuntimeError(f"HTTP request failed after {attempts} attempts: {url}")


def ensure_ok(status: int, data: Any, *, context: str = "HTTP") -> dict[str, Any]:
    if not (200 <= status < 300):
        snippet = json.dumps(data, ensure_ascii=False)[:1200] if not isinstance(data, str) else data[:1200]
        raise RuntimeError(f"{context} {status}: {snippet}")
    if not isinstance(data, dict):
        raise RuntimeError(f"{context} returned non-object JSON: {data!r}")
    return data


def download_file(
    url: str,
    out_path: Path,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 300,
    max_attempts: int = 3,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        req = urllib.request.Request(url, headers=dict(headers or {}), method="GET")
        tmp_path: Path | None = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = int(resp.status)
                if not (200 <= status < 300):
                    if attempt + 1 < attempts and status in TRANSIENT_HTTP_STATUSES:
                        time.sleep(2**attempt)
                        continue
                    raise RuntimeError(f"Download failed with HTTP {status}: {url}")
                with tempfile.NamedTemporaryFile(dir=out_path.parent, suffix=".downloading", delete=False) as tf:
                    tmp_path = Path(tf.name)
                    while True:
                        chunk = resp.read(64 * 1024)
                        if not chunk:
                            break
                        tf.write(chunk)
                tmp_path.replace(out_path)
                tmp_path = None
                return
        except urllib.error.HTTPError as err:
            if attempt + 1 < attempts and int(err.code) in TRANSIENT_HTTP_STATUSES:
                print(f"http download transient error {err.code} (attempt {attempt + 1}/{attempts}), retrying", file=sys.stderr)
                time.sleep(2**attempt)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            if attempt + 1 < attempts:
                print(f"http download transient error ({type(exc).__name__}, attempt {attempt + 1}/{attempts}), retrying", file=sys.stderr)
                time.sleep(2**attempt)
                continue
            raise
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
