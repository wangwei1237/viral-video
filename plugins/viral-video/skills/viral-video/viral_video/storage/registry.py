"""Project-local file registry and media probing."""
import hashlib, json, os, re, shutil, subprocess, tempfile
from pathlib import Path
import sys
from viral_video.storage import ledger
from viral_video.storage.database import lock, safe

def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def read(path,default=None):
    return json.loads(path.read_text()) if path.exists() else default

def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            json.dump(value,f,indent=2,ensure_ascii=False,allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            tmp.unlink()
            raise
    tmp.replace(path)

def manifest(path,record):
    with lock(path):
        data=read(path,{} if path.name=='media_sources.json' else [])
        if isinstance(data,list) and path.name=='media_sources.json':
            data={'assets':data}
        entries=data.setdefault('assets',[]) if isinstance(data,dict) else data
        if not isinstance(entries,list): raise ValueError('Invalid asset list')
        item=dict(record)
        local=Path(item['local_path'])
        if local.is_file(): item['sha256']=sha(local)
        entries[:]=[e for e in entries if e.get('local_path')!=item['local_path']]
        entries.append(item)
        write(path,data)

def valid(sid):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}',sid): raise ValueError('Invalid shot ID')
    return sid

def probe(path):
    stream=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(path)]))['streams']
    v=next(s for s in stream if s['codec_type']=='video')
    if float(v['duration'])<=0: raise ValueError('Empty video')
    return dict(width=v['width'],height=v['height'],duration=float(v['duration']),audio=any(s['codec_type']=='audio' for s in stream))

def register(ep,sid,clip,source,method):
    valid(sid)
    ep=ep.resolve()
    reg=ep/'shot_registry.json'
    with lock(ep/"production_state.json"), lock(reg):
        data=ledger.artifacts(reg)
        history=data.setdefault(sid,[])
        digest=sha(clip)
        if history and history[-1]['sha256']==digest and Path(history[-1]['path']).is_file() and sha(history[-1]['path'])==digest:
            return history[-1]
        info=probe(clip)
        out=ep/'viral-clips'/sid/(digest+'.mp4')
        out.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=out.parent,delete=False) as f:
            tmp=Path(f.name)
        try:
            shutil.copyfile(clip,tmp)
            if sha(tmp)!=digest: raise ValueError('Source changed during import')
            tmp.replace(out)
        finally: tmp.unlink(missing_ok=True)
        item=dict(shot_id=sid,version=len(history)+1,path=str(out),sha256=digest,
                  source=str(source),method=method,review={'verdict':'PENDING'},**info)
        history.append(item)
        ledger.save_artifacts(reg,data)
        return item

def review(ep,sid,version,score,note,binding):
    if not note.strip() or not 0<=score<=10: raise ValueError('Review needs score 0–10 and evidence')
    reg=ep/'shot_registry.json'
    with lock(reg):
        data=ledger.artifacts(reg)
        row=data[sid][-1]
        if row['version']!=version or sha(row['path'])!=row['sha256']: raise ValueError('Stale review')
        row['review']=dict(binding=binding,score=score,critique=note,verdict='ACCEPT' if score>=7 else 'REJECT')
        ledger.save_artifacts(reg,data)
        return row
