"""Zero-API-cost native-resolution visual physics diagnostic probes (FFmpeg + Pillow).

Generate diagnostic media for visual inspection:
1. `<sid>_animatic_probe.png`: Full static panel alongside 1:1 native-res 2x zoomed upper/mid/lower interaction crops.
2. `<sid>_video_probe.png`: 5-phase native-res temporal contact strip (`0%`, `25%`, `50%`, `75%`, `95%` of clip duration)
   to expose 180° inverted objects, non-functional surface contact, rubbery rigid-body bending, object duplication,
   floating sits/sliding feet, and contradictory shadow/fluid dynamics.
3. `<sid>_samples.mp4`: silent continuous preview at the highest active minimum sampling rate.
"""
from __future__ import annotations

import math
import subprocess as sp
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from viral_video.domain import physics
from viral_video.probing.media import probe_duration
from viral_video.storage import ledger, physics_store
from viral_video.storage.registry import read, sha, valid, write

PHASES: tuple[float, ...] = (0.0, 0.25, 0.50, 0.75, 0.95)


def _render_animatic_probe(panel_path: Path, out_path: Path) -> None:
    from PIL import Image, ImageDraw

    with Image.open(panel_path) as raw:
        im = raw.convert("RGB")
    w, h = im.size
    # Left column: full frame; Right column: 3 stacked 2x zoomed native-detail crops (upper-center, mid-center, lower-center)
    crop_w = max(64, int(w * 0.58))
    crop_h = max(64, int(h / 3 * 0.58))
    centers_y = (int(h * 0.28), int(h * 0.52), int(h * 0.76))
    cell_h = h // 3
    canvas = Image.new("RGB", (w * 2 + 12, h), (18, 18, 22))
    canvas.paste(im, (0, 0))
    draw = ImageDraw.Draw(canvas)

    for idx, cy in enumerate(centers_y):
        x0 = max(0, (w - crop_w) // 2)
        y0 = max(0, min(h - crop_h, cy - crop_h // 2))
        box = (x0, y0, min(w, x0 + crop_w), min(h, y0 + crop_h))
        # Mark crop region subtly on left overview
        draw.rectangle(box, outline=(255, 196, 64), width=2)
        detail = im.crop(box).resize((w, cell_h - 4), Image.Resampling.LANCZOS)
        ty = idx * cell_h
        canvas.paste(detail, (w + 12, ty))
        draw.text((w + 20, ty + 8), f"2x DETAIL ZONE {idx + 1}", fill=(255, 220, 90))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG")


def _render_video_probe(video_path: Path, out_path: Path) -> dict[str, Any]:
    from PIL import Image, ImageDraw

    dur = max(0.2, float(probe_duration(video_path)))
    frames: list[tuple[float, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        tdir = Path(td)
        for idx, frac in enumerate(PHASES):
            ts = min(max(0.0, dur * frac), max(0.0, dur - 0.05))
            fp = tdir / f"f_{idx}.png"
            sp.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(video_path),
                    "-frames:v",
                    "1",
                    "-y",
                    str(fp),
                ],
                check=True,
            )
            if not fp.is_file():
                # Fallback to last decodable frame near end
                sp.run(
                    ["ffmpeg", "-v", "error", "-sseof", "-0.15", "-i", str(video_path), "-frames:v", "1", "-y", str(fp)],
                    check=True,
                )
            with Image.open(fp) as im:
                frames.append((ts, im.convert("RGB")))

    fw, fh = frames[0][1].size
    pad = 8
    header_h = 30
    total_w = len(frames) * fw + (len(frames) - 1) * pad
    canvas = Image.new("RGB", (total_w, fh + header_h), (16, 16, 20))
    draw = ImageDraw.Draw(canvas)
    for idx, (ts, img) in enumerate(frames):
        x = idx * (fw + pad)
        canvas.paste(img, (x, header_h))
        pct = int(round(PHASES[idx] * 100))
        draw.text((x + 10, 8), f"P{idx + 1} ({pct}% | {ts:.2f}s)", fill=(255, 220, 90))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG")
    return {"frame_width": fw, "frame_height": fh, "phases_s": [round(t, 3) for t, _ in frames], "duration_s": round(dur, 3)}


def _locate_animatic_panel(ep: Path, sid: str) -> Path | None:
    panel_dir = ep / "storyboard-panels"
    manifest = read(panel_dir / "panels.json", {})
    for panel in manifest.get("panels", []):
        if panel.get("shots") == [sid]:
            for image in panel.get("images", []):
                if Path(image).is_file():
                    return Path(image)
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        cand = panel_dir / f"{sid}{ext}"
        if cand.is_file():
            return cand
    return None


def _locate_shot_video(ep: Path, sid: str) -> Path | None:
    # Match production routing, including a switch from registered footage to an AI winner.
    routes = read(ep / "production_plan.json", {}).get("routes", {})
    local = ledger.artifacts(ep / "shot_registry.json").get(sid, [])
    if routes.get(sid, "local" if local else "video") != "video":
        path = Path(local[-1]["path"]) if local else None
        return path if path and path.is_file() else None
    canonical = ep / "clips" / f"{sid}.mp4"
    if canonical.is_file():
        return canonical
    versions = [p for p in canonical.parent.glob(f"{sid}-ver*.mp4") if p.stem.split("-ver")[-1].isdigit()]
    return max(versions, key=lambda p: int(p.stem.split("-ver")[-1]), default=None)


def _render_samples(video: Path, output: Path, fps: int, duration: float) -> dict[str, Any]:
    """A continuous silent preview supplements the five native-resolution stills."""
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        tmp = Path(td) / "samples.mp4"
        sp.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0", "-an",
                "-vf", f"fps={fps}:round=up,pad=ceil(iw/2)*2:ceil(ih/2)*2",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(tmp)], check=True)
        count = int(sp.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(tmp)]))
        if count < max(1, math.floor(duration * fps)):
            raise ValueError(f"{video.name}: incomplete physics preview ({count} frames)")
        tmp.replace(output)
    return {"file": output.name, "sha256": sha(output), "fps": fps, "frames": count}


def run_probes(
    project: Path,
    ep: Path,
    shots: Sequence[Mapping[str, Any]],
    scenes: Sequence[Mapping[str, Any]] = (),
    *,
    target_shot: str | None = None,
) -> dict[str, Any]:
    """Generate native-resolution animatic and/or 5-phase video physics probes and JSON reports."""
    rules, sources = physics_store.load_merged_rules(project)
    prof_by_id = physics.build_plan({"shots": shots, "scenes": scenes}, rules)["shots"]
    report_dir = ep / "physics_reports"
    report_dir.mkdir(parents=True, exist_ok=True)

    if target_shot and target_shot not in prof_by_id:
        raise ValueError(f"Unknown shot {target_shot!r}")

    results: list[dict[str, Any]] = []
    for sh in shots:
        sid = valid(str(sh["id"]))
        if target_shot and sid != target_shot:
            continue
        prof = prof_by_id[sid]
        if not target_shot and not prof["active_invariants"]:
            continue

        panel = _locate_animatic_panel(ep, sid)
        video = _locate_shot_video(ep, sid)
        if not panel and not video:
            if target_shot:
                raise ValueError(f"{sid}: no animatic panel or video available for physics probe")
            continue

        entry: dict[str, Any] = {
            "shot": sid,
            "strict": prof["strict"],
            "inspection_hash": prof["inspection_hash"],
            "checks": prof["checks"],
            "invariants": prof["active_invariants"],
            "required_fields": prof["active_invariants"],
            "triggers": prof["triggers"],
            "observation_plan": prof["observation_plan"],
            "animatic_sha256": None,
            "animatic_probe": None,
            "animatic_probe_sha256": None,
            "video_sha256": None,
            "video_probe": None,
            "video_probe_sha256": None,
        }
        if panel:
            ap_out = report_dir / f"{sid}_animatic_probe.png"
            _render_animatic_probe(panel, ap_out)
            entry["animatic_sha256"] = sha(panel)
            entry["animatic_probe"] = str(ap_out)
            entry["animatic_probe_sha256"] = sha(ap_out)
        if video:
            vp_out = report_dir / f"{sid}_video_probe.png"
            source_hash = sha(video)
            v_meta = _render_video_probe(video, vp_out)
            entry["video_meta"] = v_meta
            entry["video_sha256"] = source_hash
            entry["samples"] = _render_samples(video, report_dir / f"{sid}_samples.mp4",
                                                prof["observation_plan"]["video_min_fps"], v_meta["duration_s"])
            if source_hash != sha(video):
                raise ValueError(f"{sid}: video changed during physics probe")
            entry["video_probe"] = str(vp_out)
            entry["video_probe_sha256"] = sha(vp_out)
            entry["evidence_sha256"] = physics.evidence_digest(
                prof, source_hash, entry["video_probe_sha256"], entry["samples"]
            )

        report_path = report_dir / f"{sid}.json"
        write(report_path, entry)
        results.append(entry)

    summary = {"episode": ep.name, "sources": sources, "probed": len(results), "reports": results}
    write(report_dir / "summary.json", summary)
    return summary
