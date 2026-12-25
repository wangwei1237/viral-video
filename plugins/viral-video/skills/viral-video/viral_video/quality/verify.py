"""Verify delivered MP4 against creative_plan.json video specs (defaults: 720x1280, <=60s)."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import json, subprocess, sys
from fractions import Fraction
from pathlib import Path
from viral_video.domain.plan import video_spec

p = sys.argv[1]
plan_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(p).with_name('creative_plan.json')
if plan_path.exists():
    spec = video_spec(json.loads(plan_path.read_text()))
    target_w, target_h, max_dur = spec['width'], spec['height'], spec['max_duration']
else:
    target_w, target_h, max_dur = 720, 1280, 60.0

d = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', p]))
v, a = [next((s for s in d['streams'] if s['codec_type'] == k), {}) for k in ('video', 'audio')]
checks = {
    'mp4': 'mp4' in d['format']['format_name'].split(','),
    'duration': 0 < float(d['format'].get('duration', 0)) <= max_dur,
    'dimensions': (v.get('width'), v.get('height')) == (target_w, target_h),
    'h264': v.get('codec_name') == 'h264' and v.get('pix_fmt') == 'yuv420p',
    'fps': all(v.get(k) and v[k] != '0/0' and Fraction(v[k]) == 30 for k in ('avg_frame_rate', 'r_frame_rate')),
    'audio': a.get('codec_name') == 'aac' and a.get('sample_rate') == '48000',
}
print(json.dumps(checks))
if not all(checks.values()):
    sys.exit(1)
subprocess.run(['ffmpeg', '-v', 'error', '-xerror', '-i', p, '-f', 'null', '-'], check=True)
