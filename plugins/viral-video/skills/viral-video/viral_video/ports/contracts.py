"""Shared request and result contracts for built-ins and local processes."""
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol,Mapping,Any

IMAGE_EXTS={'.png','.jpg','.jpeg','.webp','.bmp','.gif','.tif','.tiff'}

def _stat_key(path:Path):
    st=path.stat()
    return (st.st_mtime_ns,st.st_size,st.st_ino)

def _verify_image(path:Path):
    if path.suffix.lower() not in IMAGE_EXTS:
        raise ValueError('Unsupported image format: '+path.name)
    try:
        from PIL import Image
        with Image.open(path) as img:
            w,h=img.size
            img.verify()
        if w<=0 or h<=0: raise ValueError('Invalid image dimensions')
        return
    except ImportError:
        pass
    from viral_video.storage.registry import probe
    meta=probe(path)
    if meta.get('width',0)<=0 or meta.get('height',0)<=0:
        raise ValueError('Unreadable image output: '+path.name)

def _verify_audio(path:Path):
    import json,subprocess as sp
    raw=sp.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],text=True,timeout=20)
    data=json.loads(raw)
    streams=data.get('streams',[])
    if not any(s.get('codec_type')=='audio' for s in streams):
        raise ValueError('Invalid audio output (no audio stream): '+path.name)
    dur=float((data.get('format') or {}).get('duration') or 0)
    if dur<=0:
        dur=max((float(s.get('duration') or 0) for s in streams if s.get('codec_type')=='audio'),default=0.0)
    if dur<=0:
        raise ValueError('Invalid audio output (zero duration): '+path.name)

@dataclass(frozen=True)
class ServiceRequest:
    stage: str
    payload: Mapping[str,Any]

    def validate(self):
        fields={'text':['prompt'],'continuity':['prompt'],'image':['prompt','directory','name'],
                'edit':['prompt','directory','name','images'],'speech':['text','output','voice'],
                'review':['video_path'],'asr':['input'],'music':['prompt','output'],
                'sound':['prompt','output'],'search':['query']}
        for key in fields[self.stage]:
            if not self.payload.get(key): raise ValueError(f'Missing {self.stage}.{key}')
        if self.stage in ('image','edit'):
            name=self.payload['name']
            if Path(name).name!=name or name in ('.','..'): raise ValueError('Use a simple filename')
        if self.stage=='edit' and not isinstance(self.payload['images'],list):
            raise ValueError('Expected list of image references')

    def snapshot(self):
        if self.stage in ('image','edit'):
            folder=Path(self.payload['directory'])
            if not folder.is_dir(): return {}
            return {f.resolve():_stat_key(f) for f in folder.iterdir()
                    if f.is_file() and f.stem.startswith(self.payload['name'])}
        if self.stage in ('speech','music','sound'):
            out=Path(self.payload['output'])
            return {out.resolve():_stat_key(out)} if out.is_file() else {}
        return None

    def verify(self,data,before=None):
        if not isinstance(data,dict): raise ValueError('Expected JSON result')
        if self.stage in ('speech','music','sound'):
            out=Path(self.payload['output']).resolve()
            if not out.is_file() or not out.stat().st_size: raise ValueError('No output audio')
            if before is not None and out in before and _stat_key(out)==before[out]:
                raise ValueError('Stale output audio was not produced by this call')
            _verify_audio(out)
        if self.stage in ('text','continuity','asr') and not isinstance(data.get('text'),str):
            raise ValueError('Expected text result')
        if self.stage in ('image','edit'):
            folder=Path(self.payload['directory'])
            if not folder.is_dir(): raise ValueError('Missing generated image')
            prefix=self.payload['name']
            candidates=[]
            for f in sorted(folder.iterdir()):
                if not f.is_file() or not f.stat().st_size: continue
                if f.suffix.lower() not in IMAGE_EXTS: continue
                if not (f.stem==prefix or f.stem.startswith(prefix+'-') or f.stem.startswith(prefix+'_') or f.stem.startswith(prefix)):
                    continue
                resolved=f.resolve()
                if before is not None and resolved in before and _stat_key(resolved)==before[resolved]:
                    continue
                candidates.append(resolved)
            if not candidates:
                raise ValueError('Missing newly generated image')
            for img in candidates:
                _verify_image(img)
        return data

class RemoteTask(Protocol):
    def collect(self,task_id:str,out:Path,details:dict)->None: ...
