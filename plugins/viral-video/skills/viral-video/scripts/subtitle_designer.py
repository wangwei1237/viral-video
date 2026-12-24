"""Run from delivery directory: PLAN MASTER preview|apply."""
from pathlib import Path
import sys, subprocess as sp, re, json, statistics, hashlib
from PIL import Image, ImageStat
from plan import mode
def read(p): return json.loads(Path(p).read_text())
def save(p,x): Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2))
def ff(*args):
    sp.run(['ffmpeg','-loglevel','error','-y',*map(str,args)],check=True)
def stamp(t):
    h,r=divmod(round(t*100),360000)
    m,r=divmod(r,6000)
    return f'{h}:{m:02}:{r//100:02}.{r%100:02}'
def seconds(s):
    h,m,t= s.replace(',','.').split(':')
    return int(h)*3600+int(m)*60+float(t)
def parse(s,d):
    cues=[]
    for b in re.split(r'\n\s*\n',s.strip()):
        lines=b.strip().splitlines()
        if lines[0].isdigit(): lines.pop(0)
        a,z=map(seconds,lines[0].split('-->'))
        text=''.join(lines[1:]).strip()
        if not text or len(text)>14 or any(c in text for c in '{}\\<>') or not 0<=a<z<=d+.03 or (cues and a<cues[-1][1]):
            raise ValueError(f'Fix timing, split at phrase boundary or remove markup: {b}')
        cues.append((a,z,text))
    return cues
def ass(style,rows,path):
    font,size,color,bold=style
    if not 28<=size<=40 or not re.fullmatch('[a-fA-F0-9]{6}',color) or re.search('[,\n\r]',font): raise ValueError(style)
    rgb=color[4:]+color[2:4]+color[:2]
    out=f"""[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
ScaledBorderAndShadow: yes
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Base,{font},{size},&H00{rgb},&H00FFFFFF,&H00131210,&H80000000,{-int(bold)},0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    for (a,b,t),r in zip(cues,rows):
        y=r['y']; edge=r['outline']; shadow=r['shadow']
        if not(180<=y<=990 and 1<=edge<=4 and 0<=shadow<=2): raise ValueError(r)
        out+=f'Dialogue: 0,{stamp(a)},{stamp(b)},Base,,0,0,0,,{{\\pos(360,{y})\\bord{edge}\\shad{shadow}}}{t}\n'
    Path(path).write_text(out)
def sheet(images,cols,name):
    w,h=images[0].size
    dst=Image.new('RGB',(cols*w,((len(images)+cols-1)//cols)*h))
    for i,img in enumerate(images): dst.paste(img,(i%cols*w,i//cols*h))
    dst.save(name)
if __name__=='__main__':
    p,src,action=sys.argv[1:]
    plan=read(p); mode(plan)
    if not plan['subtitles'] or not(plan['narration'] or plan['dialogue']): sys.exit(0)
    cfg=read(Path(__file__).resolve().parents[1]/'config/subtitle_presets.json')
    if Path('subtitle_candidates.json').exists(): cfg.update(read('subtitle_candidates.json'))
    names=cfg['order'][plan['primary']]
    if len(set(names))!=3 or len(names)!=3: raise ValueError('Choose 3 styles')
    dur=float(sp.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',src]))
    cues=parse(Path('speech.srt').read_text(encoding='utf-8-sig'),dur)
    key=hashlib.sha256(Path(src).read_bytes()+str((cues,cfg,plan)).encode()).hexdigest()
    if action=='apply':
        result=read('subtitle_plan.json')
        if result['source']!=key or len(result['cues'])!=len(cues): raise ValueError('Preview again')
        win=result['selected']
        if win not in names or not result.get('reason') or not all(len(result['scores'].get(n,[]))==6 for n in names): raise ValueError('Review all candidates first')
        result['style']=cfg[win]
        ass(cfg[win],result['cues'],'speech.ass')
        save('subtitle_plan.json',result)
        sys.exit()
    if action!='preview': raise ValueError(action)
    Path('preview').mkdir(exist_ok=True)
    rows=[]; frames=[]; prev=968
    for i,(a,b,t) in enumerate(cues):
        mid=(a+b)/2
        file=f'preview/frame{i}.png'
        ff('-ss',mid,'-i',src,'-frames:v',1,'-vf','scale=720:1280',file)
        img=Image.open(file).convert('RGB')
        frames.append(img.resize((180,320)))
        def metric(y):
            s=ImageStat.Stat(img.crop((74,y-35,646,y+35)).convert('L'))
            return s.mean[0],s.stddev[0]
        choices={y:metric(y) for y in (968,868,752,330)}
        y=min(choices,key=lambda y:choices[y][1]+abs(y-968)*.05+(y!=prev)*14)
        light,detail=choices[y]; prev=y
        rows.append(dict(id=i+1,time=mid,y=y,outline=3 if detail>48 or light>165 else 1.6,shadow=int(detail>48),brightness=round(light),contrast=round(detail)))
    for j in range(0,len(frames),15): sheet(frames[j:j+15],5,f'preview/subjects{j//15}.png')
    count=min(8,len(rows))
    ids=sorted(round(i*(len(rows)-1)/max(count-1,1)) for i in range(count))
    samples=[]
    for k,name in enumerate(names):
        path=f'preview/style{k}.ass'
        ass(cfg[name],rows,path)
        for i in ids:
            file=f'preview/{k}-{i+1}.png'
            ff('-i',f'preview/frame{i}.png','-vf',f'settb=1/1000,setpts=PTS+{rows[i]["time"]}/TB,ass={path}','-frames:v',1,file)
            samples.append(Image.open(file).resize((360,640)))
    sheet([samples[k*count+i] for i in range(count) for k in range(3)],3,'preview/compare.png')
    save('subtitle_plan.json',dict(source=key,candidates=names,sample_ids=[i+1 for i in ids],selected=names[0],reason='',scores={},cues=rows))
