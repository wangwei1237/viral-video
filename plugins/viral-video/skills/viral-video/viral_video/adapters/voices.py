"""Reference voice adaptation for providers with a shared audio budget."""
import subprocess
from pathlib import Path
from viral_video.adapters.routing import catalog

def _audio_duration_s(ref: str) -> float | None:
    if ref.startswith(('https://','http://','asset://','data:')):
        return None
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                ref,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return float(proc.stdout.strip())
    except Exception:
        return None


def fit_voices(
    ep_dir: Path,
    shot_id: str,
    entries: list[tuple[str, str]],
    *,
    max_total_s: float = 14.0,
) -> list[str]:
    """Trim local multi-voice references under Seedance's total duration cap."""
    if len(entries) <= 1:
        return [ref for _, ref in entries]

    durations = [_audio_duration_s(ref) for _, ref in entries]
    known_total = sum(d for d in durations if d is not None)
    if known_total <= max_total_s:
        return [ref for _, ref in entries]

    per_ref_s = max_total_s / len(entries)
    out_dir = ep_dir / "voice-refs" / shot_id
    out_dir.mkdir(parents=True, exist_ok=True)
    fitted: list[str] = []
    for (char, ref), duration in zip(entries, durations):
        if ref.startswith(('https://','http://','asset://','data:')) or duration is None or duration <= per_ref_s:
            fitted.append(ref)
            continue
        out = out_dir / f"{char}.mp3"
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", ref,
                "-t", f"{per_ref_s:.3f}",
                "-ac", "1", "-ar", "24000",
                "-c:a", "libmp3lame", "-b:a", "128k",
                str(out),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        fitted.append(str(out))
    return fitted



def voices(name,ep,sid,entries,audios,media):
    profile=catalog()[name]
    refs=list(dict.fromkeys([r for _,r in entries]+audios))
    if not refs: return None
    if len(refs)>1 and 'multi_voice' not in profile.get('features',[]):
        raise ValueError('Model lacks multi_voice')
    if profile.get('voice_mode')=='media':
        media.extend(fit_voices(ep,sid,entries))
        media.extend(x for x in audios if x not in media)
        return None
    media.extend(x for x in refs[1:] if x not in media)
    return refs[0]
