"""Local preparation, trimming, framing, and registration of real image/video/audio media.

Agent-first sourcing: the host agent retrieves real image/video/audio assets via its own
web search / browser / download capabilities; this script performs deterministic local
validation, trimming, framing, frame extraction, audio extraction, manifest logging, and
optional shot registration into spark-video's episode state.

Subcommands:
  image  <src_path_or_url> <out_img>  [--plan P] [--fit keep|cover|contain] [--min-side 480] [--manifest M]
  video  <src_path_or_url> <out_mp4>  [--start S] [--end E | --duration D] [--mode ref|clip] [--plan P] [--fit keep|cover|contain] [--no-audio] [--register-shot ID --episode-dir DIR] [--manifest M]
  audio  <src_path_or_url> <out_aud>  [--start S] [--end E | --duration D] [--trim-silence] [--normalize] [--sample-rate 48000] [--manifest M]
  frame  <src_video>       <out_img>  [--time S] [--plan P] [--fit keep|cover|contain] [--manifest M]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess as sp
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from PIL import Image, ImageFilter, ImageOps

from plan import mode, video_spec

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _is_url(src: str) -> bool:
    return src.startswith(("http://", "https://"))


def _download_to(url: str, dest: Path, *, referer: str = "", timeout: int = 45) -> Path:
    ref = referer or f"{urllib.parse.urlsplit(url).scheme}://{urllib.parse.urlsplit(url).netloc}/"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": ref, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        dest.write_bytes(resp.read())
    return dest


def _resolve_input(src: str, tmp_dir: Path, *, referer: str = "", timeout: int = 45) -> Path:
    if _is_url(src):
        parsed = urllib.parse.urlsplit(src)
        ext = Path(parsed.path).suffix or ".bin"
        return _download_to(src, tmp_dir / f"source{ext}", referer=referer, timeout=timeout)
    p = Path(src).expanduser().resolve()
    if not p.exists():
        raise SystemExit(f"Input file not found: {p}")
    return p


def _probe(path: Path) -> dict:
    out = sp.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        text=True,
    )
    return json.loads(out)


def frame_image(img: Image.Image, target_w: int, target_h: int, fit: str) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    if fit == "keep":
        return img
    if fit == "cover":
        return ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35))
    if fit == "contain":
        bg = ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=max(18, round(min(target_w, target_h) / 36))))
        fg = ImageOps.contain(img, (target_w, target_h), method=Image.Resampling.LANCZOS)
        bg.paste(fg, ((target_w - fg.width) // 2, (target_h - fg.height) // 2))
        return bg
    raise ValueError(f"Unsupported fit mode: {fit}")


def _append_manifest(manifest_path: Path, record: dict) -> None:
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    entries: list[dict] = []
    if manifest_path.exists():
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(existing, list):
                entries = existing
        except (json.JSONDecodeError, OSError):
            entries = []
    entries = [e for e in entries if e.get("local_path") != record.get("local_path")]
    entries.append(record)
    manifest_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")


def _trim_flags(start: float | None, end: float | None, duration: float | None) -> tuple[list[str], list[str]]:
    if end is not None and duration is not None:
        raise SystemExit("Specify at most one of --end or --duration")
    pre: list[str] = []
    post: list[str] = []
    if start is not None:
        if start < 0:
            raise SystemExit("--start must be >= 0")
        pre += ["-ss", f"{start:.3f}"]
    if end is not None:
        s0 = start or 0.0
        if end <= s0:
            raise SystemExit("--end must be greater than --start")
        post += ["-t", f"{end - s0:.3f}"]
    elif duration is not None:
        if duration <= 0:
            raise SystemExit("--duration must be > 0")
        post += ["-t", f"{duration:.3f}"]
    return pre, post


def _register_clip_shot(ep_dir: Path, shot_id: str, clip_path: Path, source_desc: str, tag: str) -> dict:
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
                "provider": "real-media",
                "model": tag,
                "video_path": str(ver_clip),
                "last_frame_path": str(last_frame),
                "elapsed_s": 0.0,
                "prompt": f"real media clip from {source_desc}",
                "review": {
                    "score": 10.0,
                    "verdict": "ACCEPT",
                    "critique": f"Real media clip prepared via {tag}.",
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


def cmd_image(args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory(prefix="viral-media-") as td:
        src_path = _resolve_input(args.source, Path(td), referer=args.referer, timeout=args.timeout)
        with Image.open(src_path) as raw:
            raw.load()
            img = ImageOps.exif_transpose(raw)
            orig_w, orig_h = img.size
            if min(orig_w, orig_h) < args.min_side:
                raise SystemExit(f"Image too small ({orig_w}x{orig_h} < min_side={args.min_side})")
            if args.plan and args.fit != "keep":
                spec = video_spec(json.loads(Path(args.plan).read_text(encoding="utf-8")))
                framed = frame_image(img, spec["width"], spec["height"], args.fit)
            else:
                framed = img.convert("RGB")
        out_path = Path(args.out).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        framed.save(out_path)

    record = {
        "media_type": "image",
        "source": args.source,
        "note": args.note or "",
        "prepared_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "original_size": [orig_w, orig_h],
        "saved_size": [framed.width, framed.height],
        "fit": args.fit,
        "local_path": str(out_path),
    }
    if args.manifest:
        _append_manifest(Path(args.manifest).resolve(), record)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def cmd_video(args: argparse.Namespace) -> int:
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pre, post = _trim_flags(args.start, args.end, args.duration)

    spec = None
    if args.plan:
        plan_obj = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        mode(plan_obj)
        spec = video_spec(plan_obj)
    elif args.mode == "clip":
        raise SystemExit("--plan is required when --mode clip")

    with tempfile.TemporaryDirectory(prefix="viral-media-") as td:
        src_path = _resolve_input(args.source, Path(td), referer=args.referer, timeout=args.timeout)
        info = _probe(src_path)
        streams = info.get("streams") or []
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if not v_stream:
            raise SystemExit(f"No video stream found in {args.source}")

        fit = args.fit
        if args.mode == "clip" and fit == "keep":
            fit = "cover"

        filter_complex = None
        vf = None
        bitrate = "6M"
        if spec and fit != "keep":
            tw, th = spec["width"], spec["height"]
            bitrate = "10M" if tw * th >= 1920 * 1080 else "6M"
            if fit == "cover":
                vf = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1,fps=30"
            elif fit == "contain":
                blur = max(16, round(min(tw, th) / 36))
                filter_complex = (
                    f"[0:v]split=2[bg][fg];"
                    f"[bg]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},gblur=sigma={blur}[bgb];"
                    f"[fg]scale={tw}:{th}:force_original_aspect_ratio=decrease[fgs];"
                    f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[v]"
                )
        else:
            vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1,fps=30"

        need_audio = (args.mode == "clip") or (not args.no_audio and a_stream is not None)
        synthesize_silence = (args.mode == "clip") and (args.no_audio or a_stream is None)

        cmd = ["ffmpeg", "-v", "error", "-y", *pre, "-i", str(src_path)]
        if synthesize_silence:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]

        if filter_complex:
            cmd += ["-filter_complex", filter_complex, "-map", "[v]"]
        else:
            cmd += ["-vf", vf, "-map", "0:v:0"]

        if synthesize_silence:
            cmd += ["-map", "1:a:0", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k", "-shortest"]
        elif need_audio:
            cmd += ["-map", "0:a:0", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
        else:
            cmd += ["-an"]

        cmd += [
            *post,
            "-r", "30",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", bitrate,
            "-movflags", "+faststart",
            str(out_path),
        ]
        sp.run(cmd, check=True)

    out_info = _probe(out_path)
    ov = next(s for s in out_info["streams"] if s["codec_type"] == "video")
    record = {
        "media_type": "video",
        "usage": args.mode,
        "source": args.source,
        "note": args.note or "",
        "prepared_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "saved_size": [int(ov["width"]), int(ov["height"])],
        "duration": round(float(out_info["format"].get("duration", 0)), 3),
        "fit": fit,
        "local_path": str(out_path),
    }
    if args.register_shot:
        if not args.episode_dir:
            raise SystemExit("--episode-dir is required when using --register-shot")
        reg = _register_clip_shot(Path(args.episode_dir), args.register_shot, out_path, args.source, "trimmed-video")
        record["registered"] = {"shot_id": reg["shot_id"], "winner_path": reg["winner_path"]}
    if args.manifest:
        _append_manifest(Path(args.manifest).resolve(), record)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def cmd_audio(args: argparse.Namespace) -> int:
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pre, post = _trim_flags(args.start, args.end, args.duration)

    with tempfile.TemporaryDirectory(prefix="viral-media-") as td:
        src_path = _resolve_input(args.source, Path(td), referer=args.referer, timeout=args.timeout)
        info = _probe(src_path)
        a_stream = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "audio"), None)
        if not a_stream:
            raise SystemExit(f"No audio stream found in {args.source}")

        filters: list[str] = []
        if args.trim_silence:
            filters.append(
                "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,"
                "areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse"
            )
        if args.normalize:
            filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")

        ext = out_path.suffix.lower()
        codec_args = (
            ["-c:a", "libmp3lame", "-b:a", "192k"]
            if ext == ".mp3"
            else ["-c:a", "aac", "-b:a", "192k"]
            if ext in (".m4a", ".aac")
            else ["-c:a", "pcm_s16le"]
        )

        cmd = ["ffmpeg", "-v", "error", "-y", *pre, "-i", str(src_path), "-vn", *post]
        if filters:
            cmd += ["-af", ",".join(filters)]
        cmd += ["-ar", str(args.sample_rate), "-ac", str(args.channels), *codec_args, str(out_path)]
        sp.run(cmd, check=True)

    out_info = _probe(out_path)
    record = {
        "media_type": "audio",
        "source": args.source,
        "note": args.note or "",
        "prepared_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "duration": round(float(out_info["format"].get("duration", 0)), 3),
        "sample_rate": args.sample_rate,
        "local_path": str(out_path),
    }
    if args.manifest:
        _append_manifest(Path(args.manifest).resolve(), record)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def cmd_frame(args: argparse.Namespace) -> int:
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="viral-media-") as td:
        src_path = _resolve_input(args.source, Path(td), referer=args.referer, timeout=args.timeout)
        raw_png = Path(td) / "frame.png"
        sp.run([
            "ffmpeg", "-v", "error", "-y",
            "-ss", f"{args.time:.3f}", "-i", str(src_path),
            "-frames:v", "1", str(raw_png),
        ], check=True)
        with Image.open(raw_png) as raw:
            raw.load()
            orig_w, orig_h = raw.size
            if args.plan and args.fit != "keep":
                spec = video_spec(json.loads(Path(args.plan).read_text(encoding="utf-8")))
                framed = frame_image(raw, spec["width"], spec["height"], args.fit)
            else:
                framed = raw.convert("RGB")
        framed.save(out_path)

    record = {
        "media_type": "image",
        "usage": "extracted-frame",
        "source": args.source,
        "time": args.time,
        "note": args.note or "",
        "prepared_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "original_size": [orig_w, orig_h],
        "saved_size": [framed.width, framed.height],
        "fit": args.fit,
        "local_path": str(out_path),
    }
    if args.manifest:
        _append_manifest(Path(args.manifest).resolve(), record)
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_i = sub.add_parser("image", help="Validate/download and optionally frame a real photo")
    p_i.add_argument("source", help="Local path or http(s) URL")
    p_i.add_argument("out", help="Output image path")
    p_i.add_argument("--plan", default=None)
    p_i.add_argument("--fit", choices=["keep", "cover", "contain"], default="keep")
    p_i.add_argument("--min-side", type=int, default=480)
    p_i.add_argument("--referer", default="")
    p_i.add_argument("--note", default="")
    p_i.add_argument("--manifest", default=None)
    p_i.add_argument("--timeout", type=int, default=30)
    p_i.set_defaults(fn=cmd_image)

    p_v = sub.add_parser("video", help="Trim and prepare a real video clip (reference or direct clip)")
    p_v.add_argument("source", help="Local path or http(s) URL")
    p_v.add_argument("out", help="Output MP4 path")
    p_v.add_argument("--start", type=float, default=None)
    p_v.add_argument("--end", type=float, default=None)
    p_v.add_argument("--duration", type=float, default=None)
    p_v.add_argument("--mode", choices=["ref", "clip"], default="ref")
    p_v.add_argument("--plan", default=None)
    p_v.add_argument("--fit", choices=["keep", "cover", "contain"], default="keep")
    p_v.add_argument("--no-audio", action="store_true")
    p_v.add_argument("--register-shot", default=None)
    p_v.add_argument("--episode-dir", default=None)
    p_v.add_argument("--referer", default="")
    p_v.add_argument("--note", default="")
    p_v.add_argument("--manifest", default=None)
    p_v.add_argument("--timeout", type=int, default=60)
    p_v.set_defaults(fn=cmd_video)

    p_a = sub.add_parser("audio", help="Extract/trim audio from audio or video source")
    p_a.add_argument("source", help="Local audio/video path or http(s) URL")
    p_a.add_argument("out", help="Output audio path (.wav/.mp3/.m4a)")
    p_a.add_argument("--start", type=float, default=None)
    p_a.add_argument("--end", type=float, default=None)
    p_a.add_argument("--duration", type=float, default=None)
    p_a.add_argument("--trim-silence", action="store_true")
    p_a.add_argument("--normalize", action="store_true")
    p_a.add_argument("--sample-rate", type=int, default=48000)
    p_a.add_argument("--channels", type=int, default=1)
    p_a.add_argument("--referer", default="")
    p_a.add_argument("--note", default="")
    p_a.add_argument("--manifest", default=None)
    p_a.add_argument("--timeout", type=int, default=45)
    p_a.set_defaults(fn=cmd_audio)

    p_f = sub.add_parser("frame", help="Extract a keyframe from a video")
    p_f.add_argument("source", help="Local video path or http(s) URL")
    p_f.add_argument("out", help="Output image path")
    p_f.add_argument("--time", type=float, default=0.5)
    p_f.add_argument("--plan", default=None)
    p_f.add_argument("--fit", choices=["keep", "cover", "contain"], default="keep")
    p_f.add_argument("--referer", default="")
    p_f.add_argument("--note", default="")
    p_f.add_argument("--manifest", default=None)
    p_f.add_argument("--timeout", type=int, default=45)
    p_f.set_defaults(fn=cmd_frame)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
