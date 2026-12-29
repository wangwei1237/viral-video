"""Local assembly for mixed projects, decoupled voice/mix plans, dynamic BGM ducking/muting, and EBU R128 loudnorm."""
from __future__ import annotations

from viral_video.domain import sync as av

import subprocess as sp
import tempfile
from pathlib import Path
from typing import Any

from viral_video.storage import sync_store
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
    stop_at_s: float | None = None,
    stop_fade_s: float = 0.18,
) -> str | None:
    """Build an FFmpeg frame-evaluated volume expression for smooth BGM muting, ducking, stops, and fades."""
    factors: list[str] = [f"{float(base_gain):.6f}"]

    if fade_in_s > 0.01:
        fi = float(fade_in_s)
        factors.append(f"if(lt(t,{fi:.3f}),max(0,t/{fi:.3f}),1)")
    if fade_out_s > 0.01 and total_dur > fade_out_s:
        fo = float(fade_out_s)
        t_start = max(0.0, total_dur - fo)
        factors.append(f"if(gt(t,{t_start:.3f}),max(0,({total_dur:.3f}-t)/{fo:.3f}),1)")
    if stop_at_s is not None and 0.0 < float(stop_at_s) < total_dur:
        st = float(stop_at_s)
        sf = max(0.02, float(stop_fade_s))
        pre = max(0.0, st - sf)
        if st > pre + 0.005:
            factors.append(f"if(gte(t,{st:.3f}),0,if(gte(t,{pre:.3f}),max(0,({st:.3f}-t)/{st - pre:.3f}),1))")
        else:
            factors.append(f"if(gte(t,{st:.3f}),0,1)")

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


def _build_clip_audio_volume_expr(
    base_gain: float,
    total_dur: float,
    *,
    keep_windows: list[tuple[float, float]] | None = None,
    keep_gain: float = 1.0,
    fade_s: float = 0.12,
) -> str | None:
    """Build volume expression for concatenated clip audio (supports replace_clip_audio + keep windows)."""
    bg = max(0.0, float(base_gain))
    kg = max(0.0, float(keep_gain))
    wins = [(float(s), float(e)) for s, e in (keep_windows or []) if float(e) > float(s)]
    if not wins:
        if abs(bg - 1.0) < 1e-4:
            return None
        return f"{bg:.6f}"
    fs = max(0.02, float(fade_s))
    expr = f"{bg:.6f}"
    for s, e in wins:
        in_win = f"between(t,{s:.3f},{e:.3f})"
        # Smooth ramp in at start of keep window, ramp out at end if window ends before total_dur
        r_in_end = min(e, s + fs)
        if r_in_end > s + 0.005:
            win_gain = f"if(lt(t,{r_in_end:.3f}),{bg:.6f}+({kg - bg:.6f})*(t-{s:.3f})/{r_in_end - s:.3f},{kg:.6f})"
        else:
            win_gain = f"{kg:.6f}"
        if e < total_dur - 0.02:
            r_out_start = max(r_in_end, e - fs)
            if e > r_out_start + 0.005:
                win_gain = f"if(gt(t,{r_out_start:.3f}),{bg:.6f}+({kg - bg:.6f})*({e:.3f}-t)/{e - r_out_start:.3f},{win_gain})"
        expr = f"if({in_win},{win_gain},{expr})"
    return expr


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
    if audio.get("replace_clip_audio") and not audio.get("bgm"):
        raise ValueError("Master audio required for replace_clip_audio")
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
            if row.get("role") == "narration" and not voice and not audio.get("replace_clip_audio"):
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
            af_chain = "apad"
            if audio.get("level_clips") and not audio.get("replace_clip_audio") and meta["audio"]:
                af_chain = "loudnorm=I=-16:TP=-1.5:LRA=9,apad"
            target_dur = float(meta["duration"])
            declared_dur = row.get("duration")
            trim_to_dur = audio.get("trim_to_duration")
            if trim_to_dur is None:
                trim_to_dur = bool(audio.get("replace_clip_audio"))
            if trim_to_dur and declared_dur is not None:
                d_val = float(declared_dur)
                if 0 < d_val < target_dur and (not voice or seconds <= d_val + 0.03):
                    target_dur = d_val
            sp.run(
                cmd
                + [
                    "-map", "0:v:0",
                    "-map", track,
                    "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30",
                    "-af", af_chain,
                    "-t", f"{target_dur:.6f}",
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
        av.check_clock(audio.get("_sync_clock"), clock)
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
            default_bgm_gain = 1.0 if audio.get("replace_clip_audio") else 0.15
            layers.append(
                dict(
                    file=audio["bgm"],
                    time=0,
                    gain=audio.get("bgm_gain", default_bgm_gain),
                    is_bgm=True,
                    loop_full=bool(audio.get("bgm_loop", True)),
                    start_s=float(audio.get("bgm_start_s", 0.0)),
                    stop_at_s=audio.get("bgm_end_s"),
                    stop_fade_s=float(audio.get("bgm_stop_fade_s", 0.18)),
                )
            )
        layers += [dict(e, is_bgm=False) for e in (audio.get("effects") or [])]

        replace_clip = bool(audio.get("replace_clip_audio", False))
        clip_gain = float(audio.get("clip_audio_gain", 0.0 if replace_clip else 1.0))
        keep_windows = [
            (float(win[0]), float(win[1]))
            for win in (audio.get("clip_audio_keep_windows") or [])
            if isinstance(win, (list, tuple)) and len(win) == 2
        ]
        clip_vol_expr = _build_clip_audio_volume_expr(
            clip_gain,
            offset,
            keep_windows=keep_windows,
            keep_gain=float(audio.get("clip_audio_keep_gain", 1.0)),
            fade_s=float(audio.get("clip_keep_fade_s", 0.12)),
        )

        loudnorm = _loudnorm_filter(audio.get("loudnorm"))
        filters: list[str] = []
        base_audio_label = "[0:a]"
        if clip_vol_expr is not None:
            filters.append(f"[0:a]aresample=48000,volume='{clip_vol_expr}':eval=frame[clip0]")
            base_audio_label = "[clip0]"

        for i, layer in enumerate(layers, 1):
            if layer.get("loop_full"):
                cmd += ["-stream_loop", "-1"]
            if layer.get("start_s", 0.0) > 0:
                cmd += ["-ss", f"{float(layer['start_s']):.3f}"]
            if layer.get("loop_full"):
                cmd += ["-t", str(offset)]
            elif "length" in layer:
                cmd += ["-stream_loop", "-1", "-t", str(layer["length"])]
            elif layer.get("is_bgm"):
                cmd += ["-t", str(offset)]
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
                    stop_at_s=layer.get("stop_at_s"),
                    stop_fade_s=float(layer.get("stop_fade_s", 0.18)),
                )
                pad_sfx = f",apad=whole_dur={offset:.6f},atrim=start=0:end={offset:.6f}"
                if expr:
                    filters.append(f"[{i}:a]aresample=48000,volume='{expr}':eval=frame,adelay={delay}:all=1{pad_sfx}[a{i}]")
                else:
                    filters.append(f"[{i}:a]aresample=48000,volume={gain},adelay={delay}:all=1{pad_sfx}[a{i}]")
            else:
                filters.append(f"[{i}:a]aresample=48000,volume={gain},adelay={delay}:all=1[a{i}]")

        align_tail = f"apad=whole_dur={offset:.6f},atrim=start=0:end={offset:.6f}"
        if layers:
            post = f"{loudnorm},{align_tail}" if loudnorm else f"alimiter=limit=0.95:level=false,{align_tail}"
            filters.append(
                base_audio_label
                + "".join(f"[a{i}]" for i in range(1, len(layers) + 1))
                + f"amix=inputs={len(layers) + 1}:duration=first:normalize=0,{post}[m]"
            )
            cmd += ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[m]"]
        elif clip_vol_expr is not None:
            post = f"{loudnorm},{align_tail}" if loudnorm else align_tail
            filters.append(f"{base_audio_label}{post}[m]")
            cmd += ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[m]"]
        elif loudnorm:
            cmd += ["-af", f"{loudnorm},{align_tail}"]

        sp.run(cmd + ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", mux], check=True)
        mux_meta = probe(mux)
        if (mux_meta.get("av_drift_s") or 0) > 0.06:
            # Re-align exact audio stream length to video stream duration if AAC priming drifted past threshold.
            aligned = Path(folder) / "master_aligned.mp4"
            v_exact = float(mux_meta["duration"])
            sp.run(
                [
                    "ffmpeg", "-v", "error", "-y", "-i", str(mux),
                    "-map", "0:v:0", "-map", "0:a:0",
                    "-af", f"apad=whole_dur={v_exact:.6f},atrim=start=0:end={v_exact:.6f}",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-movflags", "+faststart", str(aligned),
                ],
                check=True,
            )
            mux_meta = probe(aligned)
            aligned.replace(mux)
        if (mux_meta["av_drift_s"] is None or mux_meta["av_drift_s"] > .06
                or mux_meta["av_start_delta_s"] is None or mux_meta["av_start_delta_s"] > 1 / av.FPS):
            raise ValueError("Master stream duration or start PTS unknown or misaligned")
        mux.replace(destination)
        write(destination.with_suffix(".shots.json"), clock)


def sync_preview(ep, shot, video):
    """Local review copy using the verified master slice, without generated sound."""
    sid = shot["id"]
    ref = sync_store.resolve_slice(ep, shot["audio_sync"])
    length = float(shot["duration"])
    if probe(video)["duration"] < length - 1 / av.FPS:
        raise ValueError(f"{sid}: candidate shorter than planned")
    folder = ep / "sync_reports"
    folder.mkdir(exist_ok=True)
    preview = folder / f"{sid}.mp4"
    with tempfile.TemporaryDirectory(dir=folder) as work:
        tmp = Path(work) / "preview.mp4"
        sp.run(["ffmpeg", "-v", "error", "-i", str(video), "-i", str(ref),
                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-c:a", "aac",
                "-t", str(length), str(tmp)], check=True)
        meta = probe(tmp)
        if (meta["av_drift_s"] is None or meta["av_drift_s"] > .06 or
                meta["av_start_delta_s"] is None or meta["av_start_delta_s"] > 1 / av.FPS):
            raise ValueError(f"{sid}: preview stream alignment failed")
        tmp.replace(preview)
    report = dict(shot=sid, sync=shot.get("sync"), video_sha256=sha(video), slice_sha256=sha(ref),
                  preview_sha256=sha(preview), technical=meta, content_status="PENDING")
    write(folder / f"{sid}.json", report)
    return dict(report=report, preview=str(preview))
