import json, subprocess, sys
from fractions import Fraction
p=sys.argv[1]
d=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',p]))
v,a=[next((s for s in d['streams'] if s['codec_type']==k),{}) for k in ('video','audio')]
checks={'mp4':'mp4' in d['format']['format_name'].split(','),'duration':0<float(d['format'].get('duration',0))<=60,
'vertical':(v.get('width'),v.get('height'))==(720,1280),'h264':v.get('codec_name')=='h264' and v.get('pix_fmt')=='yuv420p',
'fps':all(v.get(k) and v[k]!='0/0' and Fraction(v[k])==30 for k in ('avg_frame_rate','r_frame_rate')),
'audio':a.get('codec_name')=='aac' and a.get('sample_rate')=='48000'}
print(json.dumps(checks))
if not all(checks.values()): sys.exit(1)
subprocess.run(['ffmpeg','-v','error','-xerror','-i',p,'-f','null','-'],check=True)
