"""Resolve the agent's semantic choice; never infer genre from one keyword."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import json,sys
from pathlib import Path
from viral_video.domain.plan import mode,video_spec
ROOT=Path(__file__).resolve().parents[2]
def read(p): return json.loads(Path(p).read_text())
def resolve(p):
    mode(p)
    spec=video_spec(p)
    key=p.get('style_id','custom')
    if key not in read(ROOT/'config/style_registry.json'): raise ValueError('Unknown style_id')
    cfg=read(ROOT/'styles'/key/'style.json') if key!='custom' else dict(id=key,subtitle=dict(renderer='ass'),sync_ms=100)
    cfg['primary']=p['primary']
    cfg['secondary']=p['secondary']
    cfg['style_brief']=p.get('style_brief','')
    cfg['video']=spec
    sub=cfg['subtitle']
    if 'y' in sub and spec['canvas_h']!=1280:
        sub['y']=round(sub['y']*spec['canvas_h']/1280)
    for k in ('marquee','scanlines','renderer'):
        if k in p.get('subtitle_options',{}): sub[k]=p['subtitle_options'][k]
    if not p['subtitles'] or not (p['dialogue'] or p['narration']): sub['renderer']='none'
    if sub['renderer'] not in ('ass','none') and not (sub['renderer']=='html' and key=='y2k-tv-commercial'): raise ValueError('Unsupported renderer')
    return cfg
if __name__=='__main__': print(json.dumps(resolve(read(sys.argv[1])),ensure_ascii=False,indent=2))
