"""Model-neutral capability negotiation. Only user configuration may register executables."""
import importlib, json, os, re, shutil, subprocess, time
from pathlib import Path
from typing import Protocol

from viral_video.storage.ledger import record_task

ROOT=Path(__file__).resolve().parents[2]
from viral_video.adapters.catalog import ALIASES, BUILTINS, SERVICES, describe, defaults

def worker_timeout(name):
    child=external().get(name,{}).get('timeout',int(os.getenv('VIRAL_RENDER_TIMEOUT_S','900')))
    return int(child)+int(os.getenv('VIRAL_REVIEW_TIMEOUT_S','300'))+600

def config():
    p=Path(os.environ.get('VIRAL_PROVIDERS_FILE',Path.home()/'.config/viral-video/providers.json'))
    return json.loads(p.read_text()) if p.exists() else {}

def external():
    entries=config().get('adapters',{})
    for name,item in entries.items():
        if name in {*BUILTINS,*ALIASES,*SERVICES,'auto','agent'} or not re.fullmatch('[a-z][a-z0-9_-]{0,62}',name):
            raise ValueError('Reserved or invalid adapter name '+name)
        if item.get('async') and 'collect' not in item['capabilities']: raise ValueError('Async provider requires collect')
        cmd=item['command']
        if not isinstance(cmd,list) or not cmd or not Path(cmd[0]).is_absolute():
            raise ValueError('Use absolute executable argv for '+name)
    return entries

def catalog():
    rows={**describe(),**external()}
    result={}
    for name,item in rows.items():
        tools=item.get('tools',[])+item.get('command',[])[:1]
        missing=[t for t in tools if not shutil.which(t)]
        keys=item.get('keys',[])
        if keys and not any(os.getenv(k) for k in keys): missing.append('|'.join(keys))
        result[name]={k:v for k,v in item.items() if k not in ('command','keys','tools','module')}
        if 'video' in item.get('capabilities',[]):
            result[name]['unverified']=[k for k in ('ratios','resolutions','kinds','seconds') if k not in item]
        result[name].update(ready=not missing,missing=missing)
        result[name].setdefault('capabilities',['video'] if name in BUILTINS else [])
    return result

def resolve(stage,requested=None,*,features=(),duration=None,ratio=None,resolution=None,kind=None,check=True):
    name=requested or config().get('defaults',{}).get(stage,defaults(stage))
    name=ALIASES.get(name,name)
    if name=='agent' and stage in ('review','continuity','text','search'): return name
    table=catalog()
    candidates=config().get('priority',{}).get(stage,list(table)) if name=='auto' else [name]
    reasons={}
    for key in candidates:
        key=ALIASES.get(key,key)
        row=table.get(key,{})
        if stage not in row.get('capabilities',[]): continue
        lo,hi=row.get('seconds',[0,1e6])
        bad=set(features)-set(row.get('features',[]))
        if duration is not None and not lo<=duration<=hi: bad.add('duration')
        for prop,value in [('ratios',ratio),('resolutions',resolution),('kinds',kind)]:
            if value and prop in row and value not in row[prop]: bad.add(prop)
        if check: bad.update(row['missing'])
        if not bad: return key
        reasons[key]=sorted(bad)
    raise ValueError(f'No compatible {stage} adapter for {name}: {reasons}')

def invoke(name,stage,payload):
    item=external()[name]
    if stage not in item['capabilities']: raise ValueError('Unsupported stage '+stage)
    start=time.monotonic()
    proc=subprocess.run(item['command'],input=json.dumps(dict(stage=stage,request=payload),default=str),
                        capture_output=True,text=True,timeout=item.get('timeout',900))
    record_task(name,stage,{'exit':proc.returncode,'elapsed':time.monotonic()-start})
    if proc.returncode: raise RuntimeError(f'{name} exited {proc.returncode}')
    data=json.loads(proc.stdout)
    if not isinstance(data,dict) or data.get('error'): raise ValueError('Adapter returned invalid result')
    if data.get('task_id'): record_task(name,stage,{'task_id':str(data['task_id'])})
    return data

class VideoProvider(Protocol):
    def render(self, *, kind, prompt, media, voice, duration, out_path, extra) -> dict: ...

class CommandVideo:
    def __init__(self,name): self.name=name
    def collect(self,task_id,out,details):
        invoke(self.name,'collect',dict(task_id=task_id,out_path=str(out)))
    def render(self,**kwargs):
        out=Path(kwargs['out_path'])
        out.parent.mkdir(parents=True,exist_ok=True)
        if out.exists(): raise FileExistsError(out)
        result=invoke(self.name,'video',kwargs)
        if external()[self.name].get('async'):
            self.collect(result['task_id'],out,{})
        subprocess.run(['ffmpeg','-v','error','-xerror','-i',out,'-map','0:v:0','-f','null','-'],check=True)
        return dict(result,video_path=str(out),model=result.get('model',self.name))

def video(name) -> VideoProvider:
    key=resolve('video',name)
    if key in BUILTINS: return importlib.import_module('viral_video.adapters.'+BUILTINS[key]['module'])
    return CommandVideo(key)

def service(stage):
    overrides=json.loads(os.environ.get('VIRAL_SERVICES','{}'))
    return resolve(stage,overrides.get(stage))

def prepare(name,kind):
    """Freeze effective model and adapter identity, never credentials."""
    import hashlib
    from viral_video.adapters.catalog import model_id
    profile=external().get(name,BUILTINS.get(name,{}))
    key=hashlib.sha256(json.dumps(profile,sort_keys=True).encode()).hexdigest()
    return dict(model_id=model_id(name,kind,profile),adapter_revision=key,voice_mode=profile.get('voice_mode','separate'))
