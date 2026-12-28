"""Local assembly for mixed projects, decoupled voice/mix plans, dynamic BGM ducking/muting, and EBU R128 loudnorm."""
from __future__ import annotations

import subprocess as sp
import tempfile
from pathlib import Path
from typing import Any

from viral_video.storage.registry import probe, read, sha, write


def load_audio_plan(ep: Path) -> dict[str, Any]:
    """Merge legacy audio_plan.json with decoupled voice_plan.json and mix_plan.json.

    Precedence: audio_plan.json < voice_plan.json (voices) < mix_plan.json (bgm/mix/effects).
    Keeping voice_plan.json and mix_plan.json separate prevents sound-stage BGM edits from
    invalidating the upstream voice stage receipt.
    """
    merged: dict[str, Any] = {}
    legacy = read(ep / "audio_plan.json", {})
    if isinstance(legacy, dict):
        merged.update(legacy)
    voices_merged: dict[str, str] = dict(merged.get("voices") or {})
    voice_plan = read(ep / "voice_plan.json", {})
    if isinstance(voice_plan, dict):
        if isinstance(voice_plan.get("voices"), dict):
            voices_merged.update(voice_plan["voices"])
        elif voice_plan and all(isinstance(v, str) for v in voice_plan.values()):
            voices_merged.update(voice_plan)
    mix_plan = read(ep / "mix_plan.json", {})
    if isinstance(mix_plan, dict):
        for k, v in mix_plan.items():
            if k == "voices" and isinstance(v, dict):
                voices_merged.update(v)
            else:
                merged[k] = v
    if voices_merged:
        merged["voices"] = voices_merged
    return merged


def _build_bgm_volume_expr(
    base_gain: float,
    total_dur: float,
    *,
    mute_intervals: list[tuple[float, float]] | None = None,
    duck_intervals: list[tuple[float, float]] | None = None,
    duck_gain: float = 0.45,
    fade_in_s: float = 0.0,
    fade_out_s: float = 0.0,
    mute_fade_s: float = 0.6,
) -> str | None:
    """Build an FFmpeg frame-evaluated volume expression for smooth BGM muting, ducking, and fades."""
    factors: list[str] = [f"{float(base_gain):.6f}"]

    if fade_in_s > 0.01:
        fi = float(fade_in_s)
        factors.append(f"if(lt(t,{fi:.3f}),max(0,t/{fi:.3f}),1)")
    if fade_out_s > 0.01 and total_dur > fade_out_s:
        fo = float(fade_out_s)
        t_start = max(0.0, total_dur - fo)
        factors.append(f"if(gt(t,{t_start:.3f}),max(0,({total_dur:.3f}-t)/{fo:.3f}),1)")

    mf = max(0.05, float(mute_fade_s))
    for s, e in mute_intervals or []:
        if e <= s:
            continue
        pre = max(0.0, s - mf)
        post = min(total_dur, e + mf)
        in_mute = f"between(t,{s:.3f},{e:.3f})"
        ramp_dn = f"between(t,{pre:.3f},{s:.3f})"
        ramp_up = f"between(t,{e:.3f},{post:.3f})"
        dn_expr = f"max(0,({s:.3f}-t)/{max(0.05, s - pre):.3f})" if s > pre + 0.01 else "0"
        up_expr = f"max(0,(t-{e:.3f})/{max(0.05, post - e):.3f})" if post > e + 0.01 else "0"
        factors.append(f"if({in_mute},0,if({ramp_dn},{dn_expr},if({ramp_up},{up_expr},1)))")

    dg = max(0.0, min(1.0, float(duck_gain)))
    if duck_intervals and dg < 0.999:
        conds = [f"between(t,{s:.3f},{e:.3f})" for s, e in duck_intervals if e > s]
        if conds:
            any_duck = "+".join(conds)
            factors.append(f"if(gt({any_duck},0),{dg:.4f},1)")

    if len(factors) == 1:
        return None
    return "*".join(factors)


def _loudnorm_filter(cfg: Any) -> str | None:
    if not cfg:
        return None
    if cfg is True:
        return "loudnorm=I=-15:TP=-1.5:LRA=9"
    if isinstance(cfg, dict):
        ti = float(cfg.get("target_i", cfg.get("I", -15.0)))
        tp = float(cfg.get("target_tp", cfg.get("TP", -1.5)))
        lra = float(cfg.get("target_lra", cfg.get("LRA", 9.0)))
        return f"loudnorm=I={ti:.2f}:TP={tp:.2f}:LRA={lra:.2f}"
    return None


def assemble(rows, spec, audio, destination, crossfade=0):
    if not 0 <= crossfade < min(probe(r["path"])["duration"] for r in rows):
        raise ValueError("Invalid crossfade")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        parts = []
        clock = []
        offset = 0.0
        for row in rows:
            sid = row["id"]
            path = row["path"]
            meta = probe(path)
            voice = audio.get("voices", {}).get(sid)
            if row.get("role") == "narration" and not voice:
                raise ValueError("Provide cached voices for narration: " + sid)
            w, h = spec["width"], spec["height"]
            part = Path(folder) / f"{len(parts)}.mp4"
            cmd = ["ffmpeg", "-v", "error", "-i", path]
            track = "0:a:0"
            if voice:
                seconds = float(
                    sp.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", voice])
                )
                if seconds > meta["duration"] + 0.03:
                    raise ValueError("Voice longer than clip: " + sid)
                cmd += ["-i", voice]
                track = "1:a:0"
            elif not meta["audio"]:
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
                track = "1:a:0"
            sp.run(
                cmd
                + [
                    "-map", "0:v:0",
                    "-map", track,
                    "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30",
                    "-af", "apad",
                    "-t", str(meta["duration"]),
                    "-ar", "48000",
                    "-ac", "2",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    "-c:v", "libx264",
                    "-pix_fmt", "yuv420p",
                    part,
                ],
                check=True,
            )
            parts.append(part)
            end = offset + probe(part)["duration"]
            clock.append(
                dict(shot=sid, start=offset, end=end, method=row["method"], voice_sha256=sha(voice) if voice else None)
            )
            offset = end - crossfade
        offset = clock[-1]["end"]
        listing = Path(folder) / "list"
        listing.write_text("".join(f"file '{p.name}'\n" for p in parts))
        mux = Path(folder) / "master.mp4"
        cmd = ["ffmpeg", "-v", "error", "-f", "concat", "-i", listing]
        if crossfade and len(parts) > 1:
            from viral_video.media.ffmpeg_helpers import concat

            combined = concat(parts, Path(folder) / "combined.mp4", crossfade_s=crossfade)
            cmd = ["ffmpeg", "-v", "error", "-i", combined]

        by_shot_clock = {seg["shot"]: (float(seg["start"]), float(seg["end"])) for seg in clock}
        mute_intervals: list[tuple[float, float]] = []
        for sid in audio.get("mute_shots") or []:
            if sid in by_shot_clock:
                mute_intervals.append(by_shot_clock[sid])
        for win in audio.get("mute_windows") or []:
            if isinstance(win, (list, tuple)) and len(win) == 2:
                mute_intervals.append((float(win[0]), float(win[1])))

        duck_intervals: list[tuple[float, float]] = []
        if audio.get("duck_shots"):
            for sid in audio["duck_shots"]:
                if sid in by_shot_clock:
                    duck_intervals.append(by_shot_clock[sid])
        elif audio.get("duck_on_speech"):
            for r, seg in zip(rows, clock):
                if seg["voice_sha256"] or r.get("role") == "narration":
                    duck_intervals.append((float(seg["start"]), float(seg["end"])))

        layers: list[dict[str, Any]] = []
        for scene, track_file in audio.get("scene_tracks", {}).items():
            active = [seg for r, seg in zip(rows, clock) if r["scene"] == scene]
            if active:
                start = active[0]["start"]
                layers.append(
                    dict(file=track_file, time=start, length=active[-1]["end"] - start, gain=audio.get("bgm_gain", 0.15), is_bgm=True)
                )
        if audio.get("bgm"):
            layers.append(
                dict(
                    file=audio["bgm"],
                    time=0,
                    gain=audio.get("bgm_gain", 0.15),
                    is_bgm=True,
                    loop_full=True,
                )
            )
        layers += [dict(e, is_bgm=False) for e in (audio.get("effects") or [])]

        loudnorm = _loudnorm_filter(audio.get("loudnorm"))
        filters: list[str] = []
        for i, layer in enumerate(layers, 1):
            if layer.get("loop_full"):
                cmd += ["-stream_loop", "-1", "-t", str(offset)]
            elif "length" in layer:
                cmd += ["-stream_loop", "-1", "-t", str(layer["length"])]
            delay = round(1000 * float(layer["time"]))
            if not 0 <= delay < offset * 1000:
                raise ValueError("Effect outside timeline")
            cmd += ["-i", layer["file"]]
            gain = float(layer.get("gain", 1))
            if layer.get("is_bgm"):
                expr = _build_bgm_volume_expr(
                    gain,
                    offset,
                    mute_intervals=mute_intervals,
                    duck_intervals=duck_intervals,
                    duck_gain=float(audio.get("duck_gain", 0.45)),
                    fade_in_s=float(audio.get("fade_in_s", 0.0)),
                    fade_out_s=float(audio.get("fade_out_s", 0.0)),
                    mute_fade_s=float(audio.get("mute_fade_s", 0.6)),
                )
                if expr:
                    filters.append(f"[{i}:a]aresample=48000,volume='{expr}':eval=frame,adelay={delay}:all=1[a{i}]")
                else:
                    filters.append(f"[{i}:a]aresample=48000,volume={gain},adelay={delay}:all=1[a{i}]")
            else:
                filters.append(f"[{i}:a]aresample=48000,volume={gain},adelay={delay}:all=1[a{i}]")

        if layers:
            post = loudnorm if loudnorm else "alimiter=limit=0.95:level=false"
            filters.append(
                "[0:a]"
                + "".join(f"[a{i}]" for i in range(1, len(layers) + 1))
                + f"amix=inputs={len(layers) + 1}:duration=first:normalize=0,{post}[m]"
            )
            cmd += ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[m]"]
        elif loudnorm:
            cmd += ["-af", loudnorm]

        sp.run(cmd + ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", mux], check=True)
        probe(mux)
        mux.replace(destination)
        write(destination.with_suffix(".shots.json"), clock)
