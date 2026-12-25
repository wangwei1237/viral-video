"""Import aligned speech once, then derive timed outputs from timeline.json."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from viral_video.domain.style import read,resolve
from pathlib import Path
import json,subprocess as sp,sys,hashlib
def save(p,obj): Path(p).write_text(json.dumps(obj,ensure_ascii=False,indent=2))
def stamp(s):
    m,ms=divmod(round(s*1000),60000)
    return f'{m//60:02}:{m%60:02}:{ms//1000:02},{ms%1000:03}'
def timing(plan,src,init=False):
    cfg=resolve(plan)
    sub=cfg['subtitle']; renderer=sub['renderer']
    f=Path('timeline.json')
    d=json.loads(sp.check_output(['ffprobe','-v','error','-show_streams','-of','json',src]))
    v,a=[next(x for x in d['streams'] if x['codec_type']==t) for t in ('video','audio')]
    duration=float(v['duration'])
    if abs(duration-float(a['duration']))>.1 or abs(float(v.get('start_time',0))-float(a.get('start_time',0)))>.05:
        raise ValueError('Align master A/V before export')
    base=dict(master_sha256=hashlib.sha256(Path(src).read_bytes()).hexdigest(),fps=30,duration=duration,style_id=cfg['id'])
    if init:
        if f.exists(): raise FileExistsError(f)
        from viral_video.media.subtitle_designer import parse
        rows=[]
        if renderer!='none':
            for i,(s,e,t) in enumerate(parse(Path('speech.srt').read_text(encoding='utf-8-sig'),duration)):
                rows.append(dict(id=i+1,s=s,e=e,voice=t,shot='',accent=s,subtitle=dict(text=t),sfx=[],music=''))
        index=Path(src).with_suffix('.shots.json')
        shots=read(index) if index.exists() else []
        for row in rows:
            row['shot']=next((i['shot'] for i in shots if i['start']<=row['s']<i['end']),'')
        save(f,dict(**base,shots=shots,segments=rows))
        save('resolved_style.json',cfg)
        return
    if not f.exists():
        if cfg['id']!='custom': raise ValueError('Run timeline.py before delivery')
        return renderer
    tl=read(f)
    if any(tl.get(k)!=x for k,x in base.items()): raise ValueError('Stale master or style: re-align timeline')
    cues=[]; lines=[]; last=0
    for i,row in enumerate(tl['segments'],1):
        s,e,t=row['s'],row['e'],row['voice']
        if not (last<=s<e<=duration+.03 and t.strip() and '\n' not in t): raise ValueError(f'Invalid segment {i}')
        for event in row.get("sfx",[]):
            if not 0<=event["time"]<duration: raise ValueError(f"Invalid SFX time {i}")
            if event.get("on_accent") and abs(event["time"]-row["accent"])*1000>cfg["sync_ms"]+.001:
                raise ValueError(f"SFX accent mismatch {i}")
        last=e
        lines.append(f'{i}\n{stamp(s)} --> {stamp(e)}\n{t}\n')
        if renderer!='html': continue
        c=dict(pal='blue',rib=False,y=sub['y'],stickers=[])
        c.update(row['subtitle'])
        accent=row['accent']
        c.setdefault('s',accent); c.setdefault('e',e)
        ch=cfg['video']['canvas_h']
        y_min,y_max=(150,1050) if ch==1280 else (round(ch*.10),round(ch*.92))
        if not (s<=accent<e and 0<=c['s']<c['e']<=duration+.03 and
                abs(c['s']-accent)*1000<=cfg['sync_ms']+.001 and
                (not cues or cues[-1]['e']<=c['s']) and 0<len(c['text'].strip())<=sub['max_chars']
                and c['pal'] in ('blue','gold') and y_min<=c['y']<=y_max):
            raise ValueError(f'Check wordart length, position, overlap or accent at {i}')
        cues.append(c)
    if renderer!='none' and not lines: raise ValueError('No speech cues')
    if lines: Path('speech.srt').write_text('\n'.join(lines))
    if cues: save('y2k_cues.json',cues)
    save('resolved_style.json',cfg)
    return renderer
if __name__=='__main__': timing(read(sys.argv[1]),sys.argv[2],init='--sync' not in sys.argv)
