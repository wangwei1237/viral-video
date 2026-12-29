"""Pure dual-edition MP4 exporter (clean master + captioned final).

Receives pre-synced renderer choice from application orchestrator; zero sibling or quality imports.
"""
from __future__ import annotations

import json
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from typing import Any

from viral_video.core.settings import SKILL_ROOT
from viral_video.domain.plan import mode, video_spec
from viral_video.domain.style import resolve


def _stream_signature(path: Path) -> tuple[bytes, bytes]:
    frames = sp.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(path)]
    )
    audio = sp.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-c:a", "copy", "-f", "hash", "-"])
    return frames, audio


def export_editions(
    plan: dict[str, Any],
    src_master: Path | str,
    *,
    renderer: str,
    clean_out: Path = Path("final_clean.mp4"),
    final_out: Path = Path("final.mp4"),
) -> dict[str, Any]:
    mode(plan)
    spec = video_spec(plan)
    W, H, rw, rh = spec["width"], spec["height"], spec["ratio_w"], spec["ratio_h"]
    bitrate = "10M" if W * H >= 1920 * 1080 else "6M"
    src = Path(src_master).resolve(strict=True)

    if clean_out.exists() or final_out.exists():
        raise FileExistsError("Choose an empty delivery folder")

    cfg = resolve(plan)
    burn = renderer == "ass"
    if burn and not Path("speech.srt").read_text(encoding="utf-8").strip():
        raise ValueError("Missing captions")

    dims = sp.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(src)],
        text=True,
    ).strip()
    w, h = map(int, dims.split(","))
    if abs((w / h) - (rw / rh)) / (rw / rh) > 0.02:
        raise ValueError(f"Reframe master to {spec['ratio']} first")

    def encode(source: Path, out: Path, filters: str) -> None:
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-n",
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-vf",
                filters,
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-b:v",
                bitrate,
                *(["-c:a", "copy"] if out == final_out else ["-c:a", "aac", "-ar", "48000", "-b:a", "192k"]),
                "-movflags",
                "+faststart",
                str(out),
            ],
            check=True,
        )

    encode(src, clean_out, f"scale={W}:{H},setsar=1,fps=30")

    effective_renderer = renderer
    fallback_reason: str | None = None
    if burn:
        encode(clean_out, final_out, "ass=speech.ass")
    elif renderer == "html":
        options = cfg["subtitle"]
        args = ["node", str(SKILL_ROOT / "styles" / cfg["id"] / "scripts/wordart.mjs"), str(clean_out), "y2k_cues.json", str(final_out)]
        for k in ("marquee", "scanlines"):
            args += ["--" + k, "on" if options[k] else "off"]
        with tempfile.TemporaryDirectory(dir=".") as td:
            target = Path(td) / "html.mp4"
            args[4] = str(target)
            try:
                sp.run(args, check=True, timeout=300)
                target.rename(final_out)
            except (OSError, sp.SubprocessError) as exc:
                if not plan.get("subtitle_options", {}).get("allow_fallback", True):
                    raise
                effective_renderer = "pillow-simplified"
                fallback_reason = f"{type(exc).__name__}: {exc}"
                sp.run(
                    [sys.executable, "-B", str(SKILL_ROOT / "styles" / cfg["id"] / "scripts/fallback.py"), str(clean_out), str(final_out)],
                    check=True,
                )
    else:
        shutil.copyfile(clean_out, final_out)

    if _stream_signature(clean_out) != _stream_signature(final_out):
        raise ValueError("Changed frame count or audio payload")

    report: dict[str, Any] = dict(
        renderer=effective_renderer,
        requested_renderer=renderer,
        fallback=effective_renderer != renderer,
        identical_audio=True,
        matching_frames=True,
    )
    if fallback_reason:
        report["fallback_reason"] = fallback_reason
    Path("render_report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return report
