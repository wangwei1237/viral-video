"""Render a real photo into a smooth Ken Burns MP4 clip matching creative_plan.json."""
from __future__ import annotations

import argparse
import json
import subprocess as sp
import tempfile
from pathlib import Path

from viral_video.domain.plan import mode, video_spec
from viral_video.media.primitives import frame_image
from viral_video.storage.registry import register


def _zoompan_expr(motion: str, frames: int, out_w: int, out_h: int, fps: int) -> str:
    n = max(frames - 1, 1)
    if motion == "zoom-in":
        z, x, y = f"1+0.10*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif motion == "zoom-out":
        z, x, y = f"1.10-0.10*on/{n}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif motion == "pan-left":
        z, x, y = "1.10", f"(iw-iw/zoom)*(1-on/{n})", "ih/2-(ih/zoom/2)"
    elif motion == "pan-right":
        z, x, y = "1.10", f"(iw-iw/zoom)*(on/{n})", "ih/2-(ih/zoom/2)"
    elif motion == "static":
        z, x, y = "1.0", "0", "0"
    else:
        raise ValueError(f"Unsupported motion: {motion}")
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={out_w}x{out_h}:fps={fps}"


def render_kenburns(
    plan: dict,
    image_path: Path,
    out_mp4: Path,
    *,
    duration: float,
    motion: str = "zoom-in",
    fit: str = "cover",
    fps: int = 30,
) -> dict:
    mode(plan)
    spec = video_spec(plan)
    w, h = spec["width"], spec["height"]
    if duration <= 0:
        raise ValueError("duration must be > 0")
    frames = max(1, round(duration * fps))
    bitrate = "10M" if w * h >= 1920 * 1080 else "6M"

    out_mp4 = out_mp4.resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="viral-kb-") as td:
        from PIL import Image

        base_img = Path(td) / "base.png"
        work_w = (round(w * 1.25) // 2) * 2
        work_h = (round(h * 1.25) // 2) * 2
        with Image.open(image_path) as im:
            im.load()
            framed = frame_image(im, work_w, work_h, fit)
            framed.save(base_img)

        zp = _zoompan_expr(motion, frames, w, h, fps)
        vf = f"{zp},setsar=1,format=yuv420p"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(base_img),
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:cl=stereo",
                "-vf",
                vf,
                "-t",
                f"{frames / fps:.6f}",
                "-r",
                str(fps),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-b:v",
                bitrate,
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "192k",
                "-shortest",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ],
            check=True,
        )

    return {
        "video_path": str(out_mp4),
        "width": w,
        "height": h,
        "duration": round(frames / fps, 3),
        "motion": motion,
        "fit": fit,
    }


def run_kenburns(argv: list[str] | tuple[str, ...]) -> dict:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan")
    ap.add_argument("image")
    ap.add_argument("out")
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--motion", choices=["zoom-in", "zoom-out", "pan-left", "pan-right", "static"], default="zoom-in")
    ap.add_argument("--fit", choices=["cover", "contain"], default="cover")
    ap.add_argument("--register-shot", default=None)
    ap.add_argument("--episode-dir", default=None)
    args = ap.parse_args(list(argv))

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    info = render_kenburns(plan, Path(args.image), Path(args.out), duration=args.duration, motion=args.motion, fit=args.fit)
    if args.register_shot:
        if not args.episode_dir:
            raise ValueError("--episode-dir is required when using --register-shot")
        info["registered"] = register(Path(args.episode_dir), args.register_shot, Path(args.out), Path(args.image), "photo-" + args.motion)
    return info
