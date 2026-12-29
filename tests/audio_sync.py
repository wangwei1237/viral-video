#!/usr/bin/env python3
"""End-to-end verification of audio-driven lip-sync, continuous soundtrack mixing, and A/V drift gates."""
from __future__ import annotations

import json
import subprocess as sp
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins" / "viral-video" / "skills" / "viral-video"
sys.path.insert(0, str(SKILL))

from viral_video.adapters.models.catalog import BUILTIN_MODELS  # noqa: E402
from viral_video.adapters.video import prepare_voices  # noqa: E402
from viral_video.creation.prompts import prepare  # noqa: E402
from viral_video.domain.storyboard import Shot  # noqa: E402
from viral_video.media.engine import assemble  # noqa: E402
from viral_video.media.media_prep import run_media_prep  # noqa: E402
from viral_video.probing.media import probe_duration, probe_video  # noqa: E402


def _make_tone(path: Path, dur: float, freq: int = 440, channels: int = 2) -> None:
    ch = "stereo" if channels == 2 else "mono"
    sp.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-ac", str(channels), "-ar", "48000", "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
    )


def _make_clip(path: Path, dur: float, color: str = "red", freq: int = 220) -> None:
    sp.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s=360x640:r=30:d={dur}",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(path),
        ],
        check=True,
    )


def test_shot_schema_audio_sync() -> None:
    s = Shot.model_validate({
        "id": "S01-001", "scene": "S01", "prompt": "Singer performs chorus",
        "duration": 4, "kind": "r2v", "audio_sync": "audio_refs/S01-001_sync.wav",
    })
    assert s.audio_sync == "audio_refs/S01-001_sync.wav"
    assert s.model_dump()["audio_sync"] == "audio_refs/S01-001_sync.wav"
    try:
        Shot.model_validate({
            "id": "S01-002", "scene": "S01", "prompt": "Bad",
            "duration": 4, "kind": "t2v", "audio_sync": "audio_refs/S01-002_sync.wav",
        })
        raise AssertionError("Expected ValueError for audio_sync with t2v")
    except ValueError as exc:
        assert "audio_sync requires kind='r2v'" in str(exc)


def test_prompts_audio_driven_vs_timbre() -> None:
    with tempfile.TemporaryDirectory() as td:
        ep = Path(td) / "episode-001"
        ep.mkdir()
        sync_wav = ep / "S01-001_sync.wav"
        voice_wav = ep / "voice.wav"
        sync_wav.write_bytes(b"RIFF")
        voice_wav.write_bytes(b"RIFF")

        # 1. With sync_audio: AUDIO-DRIVEN SYNC, NO "NO MUSIC", Audio 1 = sync track
        p_sync = {
            "id": "S01-001",
            "prompt": "嘉靖仰天唱出副歌依然",
            "duration": 4,
            "media": [],
            "entries": [("嘉靖", str(voice_wav))],
            "audios": [str(sync_wav)],
            "sync_audio": str(sync_wav),
            "predecessor": None,
            "characters": ["嘉靖"],
        }
        out_sync = prepare(ep, p_sync, "separate")
        assert "AUDIO-DRIVEN SYNC" in out_sync, out_sync
        assert "NO MUSIC." not in out_sync, out_sync
        assert "No background music." not in out_sync, out_sync
        assert "Audio 1: Synchronized driving audio track" in out_sync, out_sync
        assert "keep mouths closed during instrumental-only or silent moments" in out_sync, out_sync

        # 2. Without sync_audio: preserves backward-compatible NO MUSIC & timbre rule
        p_normal = {
            "id": "S01-002",
            "prompt": "嘉靖平静说话",
            "duration": 4,
            "media": [],
            "entries": [("嘉靖", str(voice_wav))],
            "audios": [],
            "sync_audio": None,
            "predecessor": None,
            "characters": ["嘉靖"],
        }
        out_normal = prepare(ep, p_normal, "separate")
        assert "NO MUSIC." in out_normal, out_normal
        assert "No background music." in out_normal, out_normal
        assert "Do not treat any reference audio as background music" in out_normal, out_normal


def test_prepare_voices_orders_sync_audio_first() -> None:
    with tempfile.TemporaryDirectory() as td:
        ep = Path(td) / "episode-001"
        ep.mkdir()
        sync_wav = ep / "sync.wav"
        v1 = ep / "v1.wav"
        _make_tone(sync_wav, 5.0, freq=440)
        _make_tone(v1, 3.0, freq=330)
        profiles = BUILTIN_MODELS

        # separate voice_mode (happywan): sync_audio must be returned as primary voice (Audio 1)
        media_sep: list[str] = []
        v_sep = prepare_voices(profiles["happywan"], ep, "S01-001", [("嘉靖", str(v1))], [str(sync_wav)], media_sep, sync_audio=str(sync_wav))
        assert v_sep == str(sync_wav), (v_sep, media_sep)
        assert str(v1) in media_sep

        # media voice_mode (arkcli / mmx): sync_audio must be appended first before timbre refs
        media_prof = next(p for p in profiles.values() if p.voice_mode == "media" and "audio_ref" in p.features)
        media_med: list[str] = []
        v_med = prepare_voices(media_prof, ep, "S01-001", [("嘉靖", str(v1))], [str(sync_wav)], media_med, sync_audio=str(sync_wav))
        assert v_med is None
        assert media_med[0] == str(sync_wav), media_med


def test_slice_audio_and_engine_replace_clip_audio() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        master_song = base / "song.wav"
        _make_tone(master_song, 12.0, freq=660, channels=2)
        sb_path = base / "storyboard.json"
        sb_path.write_text(json.dumps({
            "shots": [
                {"id": "S01-001", "duration": 3},
                {"id": "S01-002", "duration": 2},
                {"id": "S01-003", "duration": 3},
            ]
        }), encoding="utf-8")

        out_dir = base / "audio_refs"
        res = run_media_prep([
            "slice-audio", str(master_song),
            "--storyboard", str(sb_path),
            "--out-dir", str(out_dir),
            "--start", "1.0",
            "--max-end", "7.0",
            "--shots", "S01-001,S01-003",
        ])
        assert len(res["slices"]) == 2
        s1, s3 = res["slices"]
        assert s1["shot"] == "S01-001" and s1["source_start"] == 1.0 and s1["source_end"] == 4.0
        assert abs(probe_duration(s1["audio_sync"]) - 3.0) < 0.08
        # S01-002 (2s) was skipped in output but advanced cursor to 6.0; max_end=7.0 means 1s song + 2s padded silence = 3.0s
        assert s3["shot"] == "S01-003" and s3["source_start"] == 6.0 and s3["source_end"] == 7.0
        assert abs(probe_duration(s3["audio_sync"]) - 3.0) < 0.08

        # Now test engine.assemble with replace_clip_audio + bgm_loop=False + bgm_end_s + clip_audio_keep_windows + exact A/V & zero cumulative drift
        c1, c2 = base / "c1.mp4", base / "c2.mp4"
        _make_clip(c1, 3.04, "red", freq=200)
        _make_clip(c2, 3.04, "blue", freq=300)
        dest = base / "master.mp4"
        assemble(
            rows=[
                {"id": "S01-001", "scene": "S01", "path": str(c1), "method": "video", "role": "drama", "duration": 3.0},
                {"id": "S01-002", "scene": "S01", "path": str(c2), "method": "video", "role": "drama", "duration": 3.0},
            ],
            spec={"width": 360, "height": 640},
            audio={
                "bgm": str(master_song),
                "bgm_gain": 1.0,
                "bgm_loop": False,
                "bgm_start_s": 1.0,
                "bgm_end_s": 4.5,
                "bgm_stop_fade_s": 0.15,
                "replace_clip_audio": True,
                "clip_audio_keep_windows": [[4.5, 6.0]],
                "loudnorm": True,
            },
            destination=dest,
            crossfade=0.0,
        )
        meta = probe_video(dest)
        shots_clock = json.loads(dest.with_suffix(".shots.json").read_text())
        assert meta["audio"] is True
        assert abs(shots_clock[1]["start"] - 3.0) < 0.02, f"Cumulative drift not eliminated: {shots_clock}"
        assert abs(meta["duration"] - 6.0) < 0.04, f"Expected trimmed 6.0s master, got {meta['duration']}"
        assert meta["av_drift_s"] <= 0.06, f"Expected aligned A/V, got drift {meta['av_drift_s']}"


def test_clock_and_source_guards():
    from unittest import TestCase
    from unittest.mock import patch
    from viral_video.domain import sync
    from viral_video.quality.inspection import _sync_review_issues
    from viral_video.storage import sync_store

    reject = TestCase().assertRaises
    with tempfile.TemporaryDirectory() as folder:
        ep = Path(folder)
        master = ep / "tone.wav"
        _make_tone(master, 9)
        shots = [dict(id=f"S01-00{i}", duration=3) for i in range(1, 4)]
        sb = ep / "storyboard.json"
        sb.write_text(json.dumps(dict(shots=shots)))
        result = run_media_prep(["slice-audio", str(master), "--storyboard", str(sb),
                                 "--out-dir", str(ep / "refs"), "--crossfade", "0.2"])
        assert [s["source_start"] for s in result["slices"]] == [0, 2.8, 5.6]
        for shot, item in zip(shots, result["slices"]):
            shot["audio_sync"] = item["audio_sync"]
        mix = dict(bgm=str(master), replace_clip_audio=True)
        timeline = sync_store.verify_sync_plan(ep, shots, mix, .2)
        assert timeline["S01-003"]["start_frame"] == 168
        reject(ValueError, sync_store.verify_sync_plan, ep, shots, mix, 0)
        reject(ValueError, sync_store.verify_sync_plan, ep, shots, dict(mix, bgm_start_s=.3))
        reject(ValueError, sync.check_clock, timeline,
               [dict(shot=s["id"], start=i * 3, end=i * 3 + 3) for i, s in enumerate(shots)])
        other = ep / "other.wav"
        _make_tone(other, 9, freq=880)
        reject(ValueError, sync_store.verify_sync_plan, ep, shots, dict(mix, bgm=str(other)))
        clip_sample = ep / "sample_clip.mp4"
        _make_clip(clip_sample, 3.0)
        assert _sync_review_issues(ep, shots[0], clip_sample) == ["S01-001: run sync-preview S01-001"]
        Path(shots[-1]["audio_sync"]).write_bytes(b"changed")
        reject(ValueError, sync_store.verify_sync_plan, ep, shots, mix)
        spec = dict(primary="dialogue", speaker_id="lead")
        reject(ValueError, sync.validate_spec, spec, "shot", None)
        reject(ValueError, sync.validate_spec, dict(primary="singing"), "shot", "ref")
        profile = ep / "cast/lead/voice/voice_profile.json"
        profile.parent.mkdir(parents=True)
        record = dict(character_id="lead", voice_id="lead-v1", language="zh-CN",
                      delivery="neutral", reference_audio="ref.wav")
        profile.write_text(json.dumps(record))
        reject(ValueError, sync_store.load_voice_profile, ep, dict(sync=spec))
        profile.write_text(json.dumps(dict(record, accent="Mandarin")))
        (profile.parent / "ref.wav").write_bytes(master.read_bytes())
        assert sync_store.load_voice_profile(ep, dict(sync=spec))["voice_id"] == "lead-v1"
        reject(ValueError, sync_store.load_voice_profile, ep, dict(sync=spec, characters=["other"]))

    streams = [dict(codec_type="video", duration="3", start_time="0", width=100, height=100),
               dict(codec_type="audio", duration="3", start_time="0.3")]
    with patch("subprocess.check_output", return_value=json.dumps(dict(streams=streams))):
        meta = probe_video("fixture")
        assert meta["av_drift_s"] == 0 and meta["av_start_delta_s"] == .3
    streams[1].pop("duration")
    with patch("subprocess.check_output", return_value=json.dumps(dict(streams=streams))):
        assert probe_video("fixture")["av_drift_s"] is None


if __name__ == "__main__":
    test_clock_and_source_guards()
    test_shot_schema_audio_sync()
    test_prompts_audio_driven_vs_timbre()
    test_prepare_voices_orders_sync_audio_first()
    test_slice_audio_and_engine_replace_clip_audio()
    print("PASS audio_sync schema, audio-driven prompts, sync_audio ordering, media slice-audio, continuous soundtrack engine, and A/V drift alignment")
