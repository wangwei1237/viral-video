"""Local timeline assembly for approved generated and local clips (zero adapter calls)."""
from __future__ import annotations

from viral_video.storage import sync_store
from viral_video.storage.registry import read

import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from viral_video.core.context import ProductionContext
from viral_video.domain.plan import video_spec
from viral_video.domain.storyboard import Storyboard
from viral_video.media.bgm import resolve_track
from viral_video.media.engine import assemble, load_audio_plan
from viral_video.media.ffmpeg_helpers import audio_atempo, mix_bgm, mux_audio, probe_duration, xfade_continuation

_CONTINUATION_XFADE_S = 1.0


def _find_continuation_clip(clips_dir: Path, shot_id: str) -> Path | None:
    promoted = clips_dir / f"{shot_id}b.mp4"
    if promoted.exists():
        return promoted
    versioned = sorted(clips_dir.glob(f"{shot_id}b-ver*.mp4"))
    return versioned[-1] if versioned else None


def _fit_tts_to_video(
    tts_wav: Path,
    video_clip: Path,
    *,
    max_tempo: float = 1.8,
    tolerance_s: float = 0.05,
) -> tuple[Path, float, float, float]:
    v_dur = probe_duration(video_clip)
    a_dur = probe_duration(tts_wav)
    if v_dur <= 0 or a_dur <= 0 or a_dur <= v_dur + tolerance_s:
        return tts_wav, 1.0, a_dur, v_dur
    tempo = min(max_tempo, a_dur / v_dur)
    dest = tts_wav.with_name(f"{tts_wav.stem}-fit.wav")
    audio_atempo(tts_wav, dest, tempo)
    return dest, tempo, a_dur, v_dur


def stitch_episode(
    ctx: ProductionContext,
    *,
    crossfade: float = 0.0,
    out_path: Path | None = None,
    precomputed_voices: dict[str, Path] | None = None,
) -> Path:
    ep = ctx.episode
    proj = ctx.project
    ep_code = ep.name.removeprefix("episode-")
    rows = [dict(r) for r in read(ep / "production_report.json")["shots"]]
    sb = Storyboard.model_validate(read(ep / "storyboard.json"))
    if [s.id for s in sb.shots] != [r["id"] for r in rows] or any(r["status"] != "ACCEPT" for r in rows):
        raise ValueError("Review every current clip before stitching")

    audio: dict[str, Any] = load_audio_plan(ep)
    if any(s.audio_sync for s in sb.shots):
        audio["_sync_clock"] = sync_store.verify_sync_plan(ep, [s.model_dump() for s in sb.shots], audio, crossfade)
        audio.setdefault("bgm_loop", False)
    spec = video_spec(read(ctx.plan_path))
    name = "viral-master" if audio or any(r["method"] != "video" for r in rows) else f"{proj.name}-{ep_code}"
    out = (out_path or ep / "final" / f"{name}.mp4").resolve()
    if out in [Path(r["path"]).resolve() for r in rows]:
        raise ValueError("Output overlaps source")

    def track(track_name: str) -> str:
        resolved = resolve_track(proj, ep, track_name)
        if not resolved:
            raise ValueError("Unknown music track " + track_name)
        return str(resolved)

    bgm = sb.bgm
    global_track = None
    if bgm and bgm.enabled and not audio.get("bgm"):
        if bgm.mode == "global" and bgm.track:
            global_track = track(bgm.track)
        if bgm.mode == "scene":
            audio["scene_tracks"] = {s.id: track(s.bgm_track) for s in sb.scenes if s.bgm_track}

    voice_map = precomputed_voices or {}
    with tempfile.TemporaryDirectory(dir=ep) as folder:
        tmp = Path(folder)
        for row, shot in zip(rows, sb.shots):
            clip = Path(row["path"])
            cont = _find_continuation_clip(ep / "clips", shot.id) if row["method"] == "video" else None
            if cont:
                joined = tmp / f"{shot.id}-joined.mp4"
                xfade_continuation(clip, cont, joined, xfade_s=_CONTINUATION_XFADE_S)
                row["path"] = str(joined)
                clip = joined
            if shot.role == "narration" and not audio.get("replace_clip_audio"):
                voices = audio.setdefault("voices", {})
                if shot.id in voices:
                    src = Path(voices[shot.id])
                elif shot.id in voice_map:
                    src = Path(voice_map[shot.id])
                else:
                    raise ValueError(f"Missing precomputed narration audio for {shot.id}")
                local = tmp / f"{shot.id}.wav"
                shutil.copyfile(src, local)
                fitted, tempo, a_dur, v_dur = _fit_tts_to_video(local, clip)
                if a_dur / tempo > v_dur + 0.03:
                    mux = tmp / f"{shot.id}-mux.mp4"
                    mux_audio(video=clip, audio=fitted, out=mux, fit="narration")
                    row["path"] = str(mux)
                voices[shot.id] = str(fitted)

        master = tmp / "master.mp4"
        assemble(rows, spec, audio, master, crossfade)
        result = master
        if global_track and bgm is not None:
            result = tmp / "mixed.mp4"
            mix_bgm(video=master, bgm=Path(global_track), out=result, fade_in_s=bgm.fade_in_s, fade_out_s=bgm.fade_out_s)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(result), out)
        shutil.move(str(master.with_suffix(".shots.json")), out.with_suffix(".shots.json"))

    print(out, file=sys.stderr)
    return out
