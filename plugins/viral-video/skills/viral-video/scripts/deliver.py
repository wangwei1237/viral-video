"""Export both editions from a finished clean master. Run in a new delivery folder."""
import subprocess as sp, sys, json, shutil
from pathlib import Path
from plan import mode
from timeline import timing
from style_resolver import ROOT,resolve
plan=json.loads(Path(sys.argv[1]).read_text())
mode(plan)
src=Path(sys.argv[2]).resolve(strict=True)
clean=Path('final_clean.mp4')
final=Path('final.mp4')
if clean.exists() or final.exists(): raise FileExistsError('Choose an empty delivery folder')
cfg=resolve(plan)
renderer=timing(plan,src)
burn=renderer=='ass'
if burn and not Path('speech.srt').read_text().strip(): raise ValueError('Missing captions')
if burn:
    sp.run([sys.executable,'-B',str(Path(__file__).with_name('subtitle_designer.py')),sys.argv[1],str(src),'apply'],check=True)
def encode(source,out,filters):
    sp.run(['ffmpeg','-v','error','-n','-i',str(source),'-map','0:v:0','-map','0:a:0',
            '-vf',filters,'-c:v','libx264','-pix_fmt','yuv420p','-b:v','6M',
            *(['-c:a','copy'] if out==final else ['-c:a','aac','-ar','48000','-b:a','192k']),
            '-movflags','+faststart',str(out)],check=True)
def verify(path):
    sp.run([sys.executable,str(Path(__file__).with_name('verify.py')),str(path)],check=True)
dims=sp.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','csv=p=0',str(src)],text=True).strip()
w,h=map(int,dims.split(','))
if w*16!=h*9: raise ValueError('Reframe master to 9:16 first')
encode(src,clean,'scale=720:1280,setsar=1,fps=30')
verify(clean)
if burn:
    encode(clean,final,"ass=speech.ass")
elif renderer=='html':
    options=cfg['subtitle']
    args=['node',str(ROOT/'styles'/cfg['id']/'scripts/wordart.mjs'),str(clean),'y2k_cues.json',str(final)]
    for k in ('marquee','scanlines'): args+=['--'+k,'on' if options[k] else 'off']
    import tempfile
    with tempfile.TemporaryDirectory(dir='.') as td:
        target=Path(td)/'html.mp4'
        args[4]=str(target)
        try:
            sp.run(args,check=True,timeout=300)
            target.rename(final)
        except (OSError,sp.SubprocessError):
            if not plan.get('subtitle_options',{}).get('allow_fallback',True): raise
            renderer='pillow-simplified'
            sp.run([sys.executable,'-B',str(ROOT/'styles'/cfg['id']/'scripts/fallback.py'),str(clean),str(final)],check=True)
else: shutil.copyfile(clean,final)
verify(final)

def signature(path):
    frames=sp.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=nb_frames','-of','csv=p=0',str(path)])
    audio=sp.check_output(['ffmpeg','-v','error','-i',str(path),'-map','0:a:0','-c:a','copy','-f','hash','-'])
    return frames,audio
if signature(clean)!=signature(final): raise ValueError('Changed frame count or audio payload')
Path('render_report.json').write_text(json.dumps(dict(renderer=renderer,identical_audio=True,matching_frames=True)))
