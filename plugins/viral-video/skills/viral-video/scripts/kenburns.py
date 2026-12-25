"""Render a real photo into a smooth Ken Burns MP4 clip matching creative_plan.json.

Optionally registers the rendered clip into spark-video's episode directory
(clips/<shot>.mp4, clips/<shot>-ver1.mp4, frames/<shot>-ver1_last.png, shots_state.json)
so `render_all.py --failed-only`, `stitch.py`, and `gate.py` mix real-photo clips
with HappyWan-rendered clips seamlessly.

Usage:
  python3 -B kenburns.py <creative_plan.json> <image_path> <out_mp4> --duration 4.0 \
      [--motion zoom-in|zoom-out|pan-left|pan-right|static] [--fit cover|contain] \
      [--register-shot S01-001 --episode-dir projects/<P>/episode-001]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from PIL import Image

from media_prep import frame_image
from plan import mode, video_spec


def _zoompan_expr(motion: str, frames: int, out_w: int, out_h: int, fps: int) -> str:
    n = max(frames - 1, 1)
    if motion == "zoom-in":
        z = f"1+0.10*on/{n}"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "zoom-out":
        z = f"1.10-0.10*on/{n}"
        x = "iw/2-(iw/zoom/2)"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "pan-left":
        z = "1.10"
        x = f"(iw-iw/zoom)*(1-on/{n})"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "pan-right":
        z = "1.10"
        x = f"(iw-iw/zoom)*(on/{n})"
        y = "ih/2-(ih/zoom/2)"
    elif motion == "static":
        z = "1.0"
        x = "0"
        y = "0"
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
        base_img = Path(td) / "base.png"
        # Upscale working canvas 1.25x so zoompan avoids subpixel shimmer
        work_w = (round(w * 1.25) // 2) * 2
        work_h = (round(h * 1.25) // 2) * 2
        with Image.open(image_path) as im:
            im.load()
            framed = frame_image(im, work_w, work_h, fit)
            framed.save(base_img)

        zp = _zoompan_expr(motion, frames, w, h, fps)
        vf = f"{zp},setsar=1,format=yuv420p"
        sp.run([
            "ffmpeg", "-v", "error", "-y",
            "-i", str(base_img),
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-vf", vf,
            "-t", f"{frames / fps:.6f}",
            "-r", str(fps),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", bitrate,
            "-c:a", "aac", "-ar", "48000", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(out_mp4),
        ], check=True)

    return {
        "video_path": str(out_mp4),
        "width": w,
        "height": h,
        "duration": round(frames / fps, 3),
        "motion": motion,
        "fit": fit,
    }


def register_shot(ep_dir: Path, shot_id: str, clip_path: Path, image_path: Path, motion: str) -> dict:
    ep_dir = ep_dir.resolve()
    clips_dir = ep_dir / "clips"
    frames_dir = ep_dir / "frames"
    clips_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    ver_clip = clips_dir / f"{shot_id}-ver1.mp4"
    win_clip = clips_dir / f"{shot_id}.mp4"
    last_frame = frames_dir / f"{shot_id}-ver1_last.png"

    if clip_path.resolve() != ver_clip.resolve():
        shutil.copy2(clip_path, ver_clip)
    shutil.copy2(ver_clip, win_clip)

    sp.run([
        "ffmpeg", "-v", "error", "-y",
        "-sseof", "-0.1", "-i", str(ver_clip),
        "-frames:v", "1", str(last_frame),
    ], check=True)

    state_path = ep_dir / "shots_state.json"
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            state = {}

    now = dt.datetime.now(dt.timezone.utc).isoformat()
    entry = {
        "shot_id": shot_id,
        "attempts": [
            {
                "version": 1,
                "status": "SUCCEEDED",
                "started_at": now,
                "finished_at": now,
                "provider": "real-photo",
                "model": f"kenburns:{motion}",
                "video_path": str(ver_clip),
                "last_frame_path": str(last_frame),
                "elapsed_s": 0.0,
                "prompt": f"real photo clip from {image_path}",
                "review": {
                    "score": 10.0,
                    "verdict": "ACCEPT",
                    "critique": "Real photo rendered directly via Ken Burns motion.",
                    "shot_id": shot_id,
                    "version": 1,
                    "ts": now,
                },
            }
        ],
        "winner_version": 1,
        "winner_path": str(win_clip),
        "needs_director_rewrite": False,
    }
    state[shot_id] = entry
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return entry


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", help="Path to creative_plan.json")
    ap.add_argument("image", help="Path to real photo image")
    ap.add_argument("out", help="Output MP4 path")
    ap.add_argument("--duration", type=float, required=True, help="Clip duration in seconds")
    ap.add_argument("--motion", choices=["zoom-in", "zoom-out", "pan-left", "pan-right", "static"], default="zoom-in")
    ap.add_argument("--fit", choices=["cover", "contain"], default="cover")
    ap.add_argument("--register-shot", default=None, help="Optional shot id to register in shots_state.json")
    ap.add_argument("--episode-dir", default=None, help="Episode directory (required with --register-shot)")
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    info = render_kenburns(
        plan,
        Path(args.image),
        Path(args.out),
        duration=args.duration,
        motion=args.motion,
        fit=args.fit,
    )
    if args.register_shot:
        if not args.episode_dir:
            raise SystemExit("--episode-dir is required when using --register-shot")
        reg = register_shot(Path(args.episode_dir), args.register_shot, Path(args.out), Path(args.image), args.motion)
        info["registered"] = {"shot_id": reg["shot_id"], "winner_path": reg["winner_path"]}
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
