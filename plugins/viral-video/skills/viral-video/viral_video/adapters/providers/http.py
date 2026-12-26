"""Stdlib HTTP JSON and streaming download transport (zero third-party pip dependencies)."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


def request_json(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 60,
) -> tuple[int, Any]:
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req_headers = dict(headers or {})
    if payload is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=payload, headers=req_headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = int(resp.status)
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        status = int(err.code)
        raw = err.read().decode("utf-8", errors="replace") if err.fp else str(err)
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {"text": raw[:4000]}
    return status, data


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
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers=dict(headers or {}), method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if not (200 <= int(resp.status) < 300):
            raise RuntimeError(f"Download failed with HTTP {resp.status}: {url}")
        with out_path.open("wb") as fh:
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
