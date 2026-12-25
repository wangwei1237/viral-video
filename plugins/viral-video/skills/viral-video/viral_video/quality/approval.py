"""Bind animatic approval to the exact compiled shots and reference images."""
import hashlib,json
from pathlib import Path

def signatures(ep):
    panel=ep/'storyboard-panels'
    manifest=json.loads((panel/'panels.json').read_text())
    sb=json.loads((ep/'storyboard.json').read_text())
    shots={s['id']:s for s in sb['shots']}
    result={}
    for item in manifest['panels']:
        images=item.get('images',[])
        if not images: continue
        for sid in item['shots']:
            h=hashlib.sha256(json.dumps(shots[sid],sort_keys=True).encode())
            for path in images: h.update(Path(path).read_bytes())
            result[sid]=h.hexdigest()
    return result

def ready(ep,ids):
    try:
        saved=json.loads((ep/'storyboard-panels/CONFIRMED').read_text())
        current=signatures(ep)
        return all(sid in current and saved.get(sid)==current[sid] for sid in ids)
    except (OSError,ValueError,KeyError): return False
