# /// script
# requires-python = ">=3.10"
# dependencies = ["pydantic>=2.5", "httpx>=0.27", "rich>=13.0"]
# ///
"""Assemble approved generated and local clips on one timeline, reusing narration where possible."""
from __future__ import annotations

if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent

from viral_video.core.env import load_pwd_dotenv                 # noqa: E402
from viral_video.domain.storyboard import Storyboard       # noqa: E402
from viral_video.media.ffmpeg_helpers import (              # noqa: E402
    concat as concat_clips,
    mux_audio as mux_audio_to_video,
    mix_bgm,
    probe_duration,
    audio_atempo,
    xfade_continuation,
)
from viral_video.media.bgm import resolve_track             # noqa: E402

load_pwd_dotenv()


_CONTINUATION_XFADE_S = 1.0


def _find_continuation_clip(clips_dir: Path, shot_id: str) -> Path | None:
    """Return the producer-rendered continuation clip for ``shot_id`` if any.

    Convention: a "b" suffix sibling of the winner clip indicates a second
    take that should be xfade-joined with the main clip before narration
    muxing — used when narration is longer than a single take can cover under
    the model's hard duration cap (e.g. happyhorse-1.0-r2v at 10s).

    Looks for ``<id>b.mp4`` first (promoted via ``--accept-version``); falls
    back to the highest-versioned ``<id>b-ver*.mp4`` so producers can simply
    leave the rendered file in place without promoting it.
    """
    promoted = clips_dir / f"{shot_id}b.mp4"
    if promoted.exists():
        return promoted
    versioned = sorted(clips_dir.glob(f"{shot_id}b-ver*.mp4"))
    return versioned[-1] if versioned else None


from viral_video.core.context import current

def _project_dir(): return current().project
def _episode_dir(required=True): return current().episode
def _projects_root(): return current().project.parent

def _synth_narration(shot, out_wav: Path, voice: str, rate: float, model: str) -> None:
    from viral_video.adapters.services import execute
    if not (shot.narration_text or '').strip(): raise ValueError('Missing narration text')
    execute('speech',dict(text=shot.narration_text,output=str(out_wav),voice=voice,rate=rate,model=model))
    if not out_wav.is_file(): raise ValueError('No narration audio received')



def _fit_tts_to_video(
    tts_wav: Path,
    video_clip: Path,
    *,
    max_tempo: float = 1.8,
    tolerance_s: float = 0.05,
) -> tuple[Path, float, float, float]:
    """Compress TTS via ffmpeg atempo so it fits inside the video clip.

    Implements the director SKILL's narration alignment rule:
        video shorter than narration → speed up narration via atempo to
        align with the clip and avoid frozen frames.

    Returns (final_wav_path, applied_tempo, audio_dur_before, video_dur).
    applied_tempo == 1.0 means audio already fit; the original wav is returned.
    When the required tempo exceeds max_tempo, applies max_tempo (a small tail
    freeze may remain — caller can warn).
    """
    v_dur = probe_duration(video_clip)
    a_dur = probe_duration(tts_wav)
    if v_dur <= 0 or a_dur <= 0:
        return tts_wav, 1.0, a_dur, v_dur
    if a_dur <= v_dur + tolerance_s:
        return tts_wav, 1.0, a_dur, v_dur
    tempo = min(max_tempo, a_dur / v_dur)
    dest = tts_wav.with_name(f"{tts_wav.stem}-fit.wav")
    audio_atempo(tts_wav, dest, tempo)
    return dest, tempo, a_dur, v_dur


def narration_audio(ep,shot,sb,tmp):
    import hashlib
    from viral_video.adapters.routing import service
    from viral_video.adapters.catalog import narration
    key=service('speech')
    opts=narration(key)
    from viral_video.storage.registry import read
    style=read(ep.parent/'creative_plan.json').get('style_id','custom')
    from viral_video.core.settings import preferences_file
    profiles=read(preferences_file(),{})
    profile=profiles.get('voices',{}).get(style,{}).get(key,{})
    opts.update({k:profile[k] for k in ('voice','rate','model') if k in profile})
    if sb.narrator_voice: opts['voice']=sb.narrator_voice
    token=hashlib.sha256(json.dumps([key,opts,shot.narration_text],sort_keys=True).encode()).hexdigest()
    cache=ep/'speech-cache'/f'{token}.wav'
    cache.parent.mkdir(exist_ok=True)
    if not cache.exists():
        generated=tmp/(token+'.wav')
        _synth_narration(shot,generated,**opts)
        if probe_duration(generated)<=0: raise ValueError('Empty narration')
        generated.replace(cache)
    return cache

def main():
    from viral_video.storage.registry import read,sha
    from viral_video.domain.plan import video_spec
    from viral_video.media.engine import assemble
    ap=argparse.ArgumentParser()
    ap.add_argument('--crossfade',type=float,default=0)
    ap.add_argument('--out',type=Path)
    args=ap.parse_args()
    ep=_episode_dir()
    rows=read(ep/'production_report.json')['shots']
    sb=Storyboard.model_validate(read(ep/'storyboard.json'))
    if [s.id for s in sb.shots]!=[r['id'] for r in rows] or any(r['status']!='ACCEPT' for r in rows):
        raise ValueError('Review every current clip before stitching')
    audio=read(ep/'audio_plan.json',{})
    spec=video_spec(read(ep.parent/'creative_plan.json'))
    name='viral-master' if audio or any(r['method']!='video' for r in rows) else ep.parent.name+'-'+os.environ['VIRAL_EPISODE']
    out=(args.out or ep/'final'/(name+'.mp4')).resolve()
    if out in [Path(r['path']).resolve() for r in rows]: raise ValueError('Output overlaps source')
    def track(name):
        path=resolve_track(project_id=ep.parent.name,episode_id=os.environ['VIRAL_EPISODE'],name=name)
        if not path: raise ValueError('Unknown music track '+name)
        return str(path)
    bgm=sb.bgm
    global_track=None
    if bgm and bgm.enabled and not audio.get('bgm'):
        if bgm.mode=='global': global_track=track(bgm.track)
        if bgm.mode=='scene': audio['scene_tracks']={s.id:track(s.bgm_track) for s in sb.scenes if s.bgm_track}
    with tempfile.TemporaryDirectory(dir=ep) as folder:
        tmp=Path(folder)
        for row,shot in zip(rows,sb.shots):
            clip=Path(row['path'])
            cont=_find_continuation_clip(ep/'clips',shot.id) if row['method']=='video' else None
            if cont:
                joined=tmp/(shot.id+'-joined.mp4')
                xfade_continuation(clip,cont,joined,xfade_s=_CONTINUATION_XFADE_S)
                row['path']=str(joined)
                clip=joined
            if shot.role=='narration':
                voices=audio.setdefault('voices',{})
                src=Path(voices[shot.id]) if shot.id in voices else narration_audio(ep,shot,sb,tmp)
                local=tmp/(shot.id+'.wav')
                shutil.copyfile(src,local)
                fitted,tempo,a,v=_fit_tts_to_video(local,clip)
                if a/tempo>v+.03:
                    mux=tmp/(shot.id+'-mux.mp4')
                    mux_audio_to_video(video=clip,audio=fitted,out=mux,fit='narration')
                    row['path']=str(mux)
                voices[shot.id]=str(fitted)
        master=tmp/'master.mp4'
        assemble(rows,spec,audio,master,args.crossfade)
        result=master
        if global_track:
            result=tmp/'mixed.mp4'
            mix_bgm(video=master,bgm=Path(global_track),out=result,fade_in_s=bgm.fade_in_s,fade_out_s=bgm.fade_out_s)
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.move(str(result),out)
        shutil.move(str(master.with_suffix('.shots.json')),out.with_suffix('.shots.json'))
    print(out,file=sys.stderr)

if __name__=='__main__': main()
