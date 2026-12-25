import hashlib, json
from viral_video.core.context import current
from viral_video.storage.registry import sha

ep=current().episode
project=ep.parent
SUBTITLE_ONLY_KEYS=('subtitle_options',)

def plan_hash(path,*,include_subtitles=False):
    raw=json.loads(path.read_text())
    if not include_subtitles and isinstance(raw,dict):
        raw={k:v for k,v in raw.items() if k not in SUBTITLE_ONLY_KEYS}
    return hashlib.sha256(json.dumps(raw,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def inputs():
    paths=[project/'creative_plan.json',project/'media_sources.json',project/'lore.md']
    paths+=[ep/n for n in ['cast.json','movie_set.json','props.json','production_plan.json']]
    paths+=list((ep/'scenes').glob('scene-*.*'))
    for root in (project,ep):
        for name in ('cast','movie-set','props'):
            paths.extend(f for f in (root/name).rglob('*') if f.is_file() and not f.name.startswith('.'))
    result={}
    plan_path=(project/'creative_plan.json').resolve()
    for f in sorted(paths):
        if not f.is_file(): continue
        key=str(f.relative_to(project))
        result[key]=plan_hash(f,include_subtitles=False) if f.resolve()==plan_path else sha(f)
    return result
