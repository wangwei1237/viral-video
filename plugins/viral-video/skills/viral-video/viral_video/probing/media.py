"""Stateless media probing and stream/codec verification via Pillow and FFmpeg/FFprobe."""
from __future__ import annotations

import json
import subprocess as sp
from fractions import Fraction
from pathlib import Path

from viral_video.ports.contracts import IMAGE_EXTS


def probe_duration(path: Path | str) -> float:
    """Return media duration in seconds via ffprobe, or 0.0 if unavailable."""
    r = sp.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def probe_video(path: Path | str) -> dict:
    """Probe primary video stream dimensions, duration, and audio presence."""
    raw = sp.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)], text=True)
    streams = json.loads(raw)["streams"]
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v:
        raise ValueError(f"No video stream: {path}")
    dur = float(v.get("duration") or 0) or probe_duration(path)
    if dur <= 0:
        raise ValueError("Empty video")
    return dict(
        width=int(v["width"]),
        height=int(v["height"]),
        duration=dur,
        audio=any(s.get("codec_type") == "audio" for s in streams),
    )


def verify_image(path: Path) -> None:
    if path.suffix.lower() not in IMAGE_EXTS:
        raise ValueError("Unsupported image format: " + path.name)
    try:
        from PIL import Image

        with Image.open(path) as img:
            w, h = img.size
            img.verify()
        if w <= 0 or h <= 0:
            raise ValueError("Invalid image dimensions")
        return
    except ImportError:
        pass
    meta = probe_video(path)
    if meta.get("width", 0) <= 0 or meta.get("height", 0) <= 0:
        raise ValueError("Unreadable image output: " + path.name)


def verify_audio(path: Path) -> None:
    raw = sp.check_output(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        text=True,
        timeout=20,
    )
    data = json.loads(raw)
    streams = data.get("streams", [])
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise ValueError("Invalid audio output (no audio stream): " + path.name)
    dur = float((data.get("format") or {}).get("duration") or 0)
    if dur <= 0:
        dur = max((float(s.get("duration") or 0) for s in streams if s.get("codec_type") == "audio"), default=0.0)
    if dur <= 0:
        raise ValueError("Invalid audio output (zero duration): " + path.name)


def verify_video_decode(path: Path | str, *, video_only: bool = True) -> None:
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-i", str(path)]
    if video_only:
        cmd += ["-map", "0:v:0"]
    cmd += ["-f", "null", "-"]
    sp.run(cmd, check=True)


def verify_mp4_spec(
    path: Path | str,
    *,
    target_w: int = 720,
    target_h: int = 1280,
    max_dur: float = 60.0,
) -> dict[str, bool]:
    raw = sp.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        text=True,
    )
    d = json.loads(raw)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
    fmt_names = (d.get("format", {}).get("format_name") or "").split(",")
    checks = {
        "mp4": "mp4" in fmt_names,
        "duration": 0 < float(d.get("format", {}).get("duration", 0)) <= max_dur,
        "dimensions": (v.get("width"), v.get("height")) == (target_w, target_h),
        "h264": v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p",
        "fps": all(
            v.get(k) and v[k] != "0/0" and Fraction(v[k]) == 30
            for k in ("avg_frame_rate", "r_frame_rate")
        ),
        "audio": a.get("codec_name") == "aac" and a.get("sample_rate") == "48000",
    }
    return checks
