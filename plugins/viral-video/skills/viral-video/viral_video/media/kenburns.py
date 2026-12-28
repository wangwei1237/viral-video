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
from viral_video.probing.motion import inspect_motion


MOTIONS = ("zoom-in", "zoom-out", "pan-left", "pan-right", "static")


def camera_path(motion, frames, size, base_size, anchor=(.5, .5), strength=.10):
    if motion not in MOTIONS or len(anchor) != 2 or not all(0 <= n <= 1 for n in anchor):
        raise ValueError("Invalid motion or anchor")
    w, h = size
    bw, bh = base_size
    for i in range(frames):
        t = i / max(1, frames - 1)
        t = t*t*(3 - 2*t)
        x, y = anchor
        amount = 1.0
        if motion == "static":
            amount = 0.
        elif motion.startswith("pan-"):
            x = t if motion == "pan-right" else 1-t
        else:
            amount = t if motion == "zoom-in" else 1-t
        zoom = 1 + strength*amount
        yield (bw/zoom/w, 0, x*(bw-bw/zoom), 0, bh/zoom/h, y*(bh-bh/zoom))


def render_kenburns(
    plan: dict,
    image_path: Path,
    out_mp4: Path,
    *,
    duration: float,
    motion: str = "zoom-in",
    fit: str = "cover",
    fps: int = 30,
    anchor: tuple[float, float] = (.5, .5),
    foreground: Path | None = None,
) -> dict:
    mode(plan)
    spec = video_spec(plan)
    w, h = spec["width"], spec["height"]
    if duration <= 0 or fps <= 0:
        raise ValueError("duration and fps must be > 0")
    frames = max(1, round(duration * fps))
    bitrate = "10M" if w * h >= 1920 * 1080 else "6M"

    out_mp4 = out_mp4.resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    from PIL import Image, ImageOps

    size = (w, h)
    base_size = (round(w*1.25), round(h*1.25))
    with Image.open(image_path) as im:
        base = frame_image(im, *base_size, fit)
        original_size = ImageOps.exif_transpose(im).size
    overlay = None
    foreground_track = None
    if foreground:
        if fit != "cover" or motion == "static":
            raise ValueError("Parallax requires cover and a moving camera")
        with Image.open(foreground) as layer:
            layer = ImageOps.exif_transpose(layer)
            alpha = layer.getchannel("A").getextrema() if "A" in layer.getbands() else None
            if layer.size != original_size or not alpha or alpha[0] == 255 or alpha[1] == 0:
                raise ValueError("Supply a transparent foreground aligned with the clean background")
            overlay = ImageOps.fit(layer.convert("RGBA"), base_size, centering=(.5, .35))

    matrices = list(camera_path(motion, frames, size, base_size, anchor))
    if overlay is not None:
        front = list(camera_path(motion, frames, size, base_size, anchor, .13))
        foreground_track = (overlay.getchannel("A"), front)
    with tempfile.TemporaryDirectory(prefix="viral-kb-", dir=out_mp4.parent) as td:
        candidate = Path(td) / "candidate.mp4"
        cmd = ["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{w}x{h}", "-framerate", str(fps), "-i", "pipe:0",
               "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
               "-t", f"{frames/fps:.8f}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-b:v", bitrate, "-c:a", "aac", "-ar", "48000", "-b:a", "192k",
               "-movflags", "+faststart", str(candidate)]
        with sp.Popen(cmd, stdin=sp.PIPE) as proc:
            for index, matrix in enumerate(matrices):
                frame = base.transform(size, Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC)
                if overlay is not None:
                    layer = overlay.transform(size, Image.Transform.AFFINE, front[index], Image.Resampling.BICUBIC)
                    frame.paste(layer, mask=layer.getchannel("A"))
                proc.stdin.write(frame.tobytes())
        if proc.returncode:
            raise sp.CalledProcessError(proc.returncode, cmd)
        report = inspect_motion(candidate, size, matrices, static=motion == "static", foreground=foreground_track)
        if not report["passed"]:
            raise ValueError(f"Motion jitter detected before registration: {report}")
        candidate.replace(out_mp4)

    return {
        "video_path": str(out_mp4),
        "width": w,
        "height": h,
        "duration": round(frames / fps, 3),
        "motion": motion,
        "fit": fit,
        "motion_quality": report,
        "anchor": list(anchor),
        "foreground": str(foreground) if foreground else None,
    }


def run_kenburns(argv: list[str] | tuple[str, ...]) -> dict:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan")
    ap.add_argument("image")
    ap.add_argument("out")
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--motion", choices=MOTIONS, default="zoom-in")
    ap.add_argument("--fit", choices=["cover", "contain"], default="cover")
    ap.add_argument("--anchor", type=float, nargs=2, default=(.5, .5), metavar=("X", "Y"))
    ap.add_argument("--foreground", type=Path)
    ap.add_argument("--register-shot", default=None)
    ap.add_argument("--episode-dir", default=None)
    args = ap.parse_args(list(argv))

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    if args.register_shot and not args.episode_dir:
        raise ValueError("--episode-dir is required when using --register-shot")
    info = render_kenburns(
        plan, Path(args.image), Path(args.out), duration=args.duration, motion=args.motion,
        fit=args.fit, anchor=tuple(args.anchor), foreground=args.foreground,
    )
    if args.register_shot:
        info["registered"] = register(
            Path(args.episode_dir), args.register_shot, Path(args.out), Path(args.image), "photo-" + args.motion,
            motion_info={k: info[k] for k in ("motion_quality", "anchor", "foreground", "fit")},
        )
    return info
