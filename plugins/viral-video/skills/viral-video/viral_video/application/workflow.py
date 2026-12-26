"""File-backed direction decisions and deterministic per-stage execution."""
if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import hashlib,json,os,shutil,subprocess as sp,sys
from graphlib import TopologicalSorter
from pathlib import Path
from importlib.util import find_spec
from viral_video.storage.registry import read,write,lock,sha
from viral_video.domain.style import resolve
from viral_video.quality import inspection as quality
BIN=Path(__file__).resolve().parent
from viral_video.storage import ledger
from viral_video.adapters import routing
from viral_video.adapters import services
from viral_video.core.version import VERSION
from viral_video.core.env import load_pwd_dotenv
load_pwd_dotenv()
from viral_video.core.context import current
ep=current().episode
project=ep.parent
plan=project/'creative_plan.json'
entry=[BIN.parents[1]/'scripts/viral',project.name]
production=read(ep/'production_plan.json',{})
os.environ['VIRAL_SERVICES']=json.dumps(production.get('services',{}))

def doctor():
    required={t:bool(shutil.which(t)) for t in ('ffmpeg','ffprobe','uv')}
    required.update(pillow=bool(find_spec('PIL')),python=sys.version_info>=(3,10))
    if required['ffmpeg']:
        required['libass']=' ass ' in sp.check_output(['ffmpeg','-hide_banner','-filters'],text=True,stderr=sp.DEVNULL)
    return dict(ok=all(required.values()),version=VERSION,required=required,providers=routing.catalog())

def graph():
    if not plan.exists(): raise ValueError('Create creative_plan.json first')
    cfg=read(plan)
    resolve(cfg)
    mode_file=BIN.parents[1]/'modes'/cfg['primary']/'workflow.json'
    if mode_file.is_file():
        order=read(mode_file)
    else:
        profiles=read(BIN.parents[1]/'config/workflows.json')
        order=profiles[cfg['primary']]
    deps={}
    previous=[]
    for group in order:
        for stage in group: deps[stage]=previous
        previous=group
    for name,extra in production.get('dependencies',{}).items():
        if name not in deps or not isinstance(extra,list): raise ValueError('Invalid dependencies')
        deps[name]=list(dict.fromkeys([*deps[name],*extra]))
    if any(not isinstance(v,list) or set(v)-set(deps) for v in deps.values()):
        raise ValueError('Unknown workflow dependency')
    return {k:deps[k] for k in TopologicalSorter(deps).static_order()}

def snapshot():
    with ledger.connect(ep) as db:
        return {k:ledger.decode(ep,v) for k,v in db.execute('SELECT stage,data FROM receipts WHERE episode=?',(ep.name,))}


def progress():
    history=snapshot()
    results={}
    for stage,parents in graph().items():
        row=history.get(stage,{})
        status='BLOCKED' if any(results[k]['status']!='DONE' for k in parents) else 'READY'
        fingerprint=None
        if status=='READY' and row:
            files=quality.resolve_files(stage,row)
            if files and all(f.is_file() for f in files):
                fingerprint=quality.signature(stage,parents,results,files)
                if fingerprint==row['signature']: status='DONE'
        results[stage]=dict(status=status,signature=fingerprint)
    return results

def require(stage):
    if progress()[stage]['status']=='BLOCKED': raise ValueError('BLOCKED: '+stage+' requires accepted upstream artifacts')

def finish(stage,*artifacts):
    assess_path=None
    files=[]
    it=iter(artifacts)
    for tok in it:
        if tok=='--assess':
            try: assess_path=next(it)
            except StopIteration: raise ValueError('--assess requires a JSON result file path')
        elif tok.startswith('--assess='):
            assess_path=tok.split('=',1)[1]
            if not assess_path: raise ValueError('--assess requires a JSON result file path')
        else:
            files.append(tok)
    assessment=read(Path(assess_path)) if assess_path else None
    return quality.cycle(stage,tuple(files),graph(),progress,assessment=assessment)

def rendered(path):
    # The worker confirms completion only. Clip quality is a separate review.
    path=Path(path).resolve()
    with lock(ep/'workflow'):
        current=progress()
        if current['render']['status']=='BLOCKED': raise ValueError('Stale render')
        sig=quality.signature('render',graph()['render'],current,[path])
        ticket=dict(id=__import__('uuid').uuid4().hex,stage='render',signature=sig,
                    files=[str(path)],non_implicit=[str(path)],explicit=[str(path)],
                    criteria=quality.criteria('render'),attempt=1)
        return quality.record(ticket,'PASS',dict(source='worker',evidence='Completed batch. Review still required.'))

def run(script,*argv):
    sp.run([sys.executable,BIN.parent/'media'/(script+'.py'),*argv],check=True)

def stage(name,*args):
    if name in ('compile','render','stitch','status'): sp.run([*entry,name,*args],check=True)
    elif name=='animatic': sp.run([*entry,'storyboard','animatic',*args],check=True)
    elif name in ('timeline','subtitle','delivery'):
        require(name)
        master=Path(args[0]).resolve(strict=True)
        if name in ('timeline','subtitle','delivery') and str(master) not in snapshot()['editing']['files']:
            raise ValueError('Master changed since editing')
        if name=='delivery':
            accepted=snapshot()['quality']
            if str(master) not in accepted['files']: raise ValueError('Unreviewed master')
            run('deliver',plan,master)
            from viral_video.presentation import viewer
            viewer.refresh(quiet=True)
        else: run('timeline',plan,master,*(['--sync'] if name=='subtitle' else []))
    elif name in ('image','edit','speech','music','sound','asr','text','search','continuity'):
        if current().intent=='production' and plan.exists():
            states=progress()
            if name in ('image','edit'):
                active=('character','scene','prop','graphics','assets','animatic')
                if not any(states.get(k,{}).get('status')=='READY' for k in active):
                    raise ValueError(f'BLOCKED: {name} requires an active visual/animatic stage or use preview')
            elif name=='speech':
                if 'voice' in states and states['voice']['status']=='BLOCKED':
                    raise ValueError('BLOCKED: speech requires voice prerequisites or use preview')
            elif name in ('music','sound'):
                if 'sound' in states and states['sound']['status']=='BLOCKED':
                    raise ValueError(f'BLOCKED: {name} requires sound prerequisites or use preview')
        return services.execute(name,read(Path(args[0])))
    elif name in graph():
        return dict(delegate='agent',stage=name,dependencies=graph()[name],status=progress()[name])
    else: raise ValueError('Unknown stage '+name)

def main(cmd,*args):
    if cmd in ('check','doctor'): return doctor()
    if cmd=='providers': return routing.catalog()
    if cmd=='events': return ledger.events(ep)
    if cmd=='workflow': return graph()
    if cmd=='resume':
        result=progress()
        queue=[k for k,v in result.items() if v['status']=='READY']
        latest={r['stage']:r for r in quality.history()}
        return dict(ready=queue,stages=result,inspections={k:latest[k] for k in queue if k in latest and latest[k]['status']!='PASS'})
    if cmd in ('finish','inspect'):
        res=finish(*args)
        if isinstance(res,dict) and res.get('status')=='PASS' and res.get('stage') in ('character','scene','prop','assets','compile','animatic','render','review','editing','delivery'):
            from viral_video.presentation import viewer
            viewer.refresh(quiet=True)
        return res
    if cmd=='require': return require(*args)
    if cmd=='assess':
        res=quality.decide(args[0],read(Path(args[1])),graph(),progress)
        if isinstance(res,dict) and res.get('status')=='PASS' and res.get('stage') in ('character','scene','prop','assets','compile','animatic','render','review','editing','delivery'):
            from viral_video.presentation import viewer
            viewer.refresh(quiet=True)
        return res
    if cmd=='history': return quality.history(*args)
    if cmd=='audit':
        stages=progress()
        return dict(accepted=all(x['status']=='DONE' for x in stages.values()),stages=stages,
                    records=quality.history(),database=str(project/'production.db'))
    if cmd=='criteria': return {k:quality.criteria(k) for k in graph()}
    if cmd=='run': return stage(*args)
    if cmd=='estimate': return json.loads(sp.check_output([*entry,'render','--dry-run',*args]))
    if cmd=='paths':
        from viral_video.core.settings import config_dir
        return dict(project=str(project),episode=str(ep),database=str(project/'production.db'),config=str(config_dir()))
    if cmd=='relocate':
        from viral_video.storage.database import relocate
        with lock(project/'relocate'): return relocate(project,args[0])
    if cmd=='migrate':
        db=project/'production.db'
        with lock(ep/'production_state.json'):
            state=ledger.restore(ep/'production_state.json')
            for name in ['shots_state.json','shot_registry.json','production_state.json','production_plan.json']:
                f=ep/name
                if f.exists():
                    read(f)
                    backup=ep/'before-v2'/name
                    backup.parent.mkdir(exist_ok=True)
                    if not backup.exists(): shutil.copy2(f,backup)
            for name in ('shots_state.json','shot_registry.json'):
                ledger.artifacts(ep/name)
            ledger.commit(ep/'production_state.json',state)
            with ledger.connect(ep) as conn:
                backups=dict(conn.execute('SELECT episode,backup FROM imports'))
            old=ep/'production.db'
            if ep.name in backups and old.is_file():
                from viral_video.storage.database import archive_legacy
                archive_legacy(old,project/backups[ep.name])
        return dict(database=str(db),backups=backups,next='compile')
    raise ValueError('Use check, providers, workflow, finish, resume, run, migrate, estimate or events')

if __name__=='__main__':
    try:
        result=main(*sys.argv[1:])
        if result is not None: print(json.dumps(result,ensure_ascii=False,indent=2))
        if isinstance(result,dict) and result.get('ok') is False: sys.exit(1)
    except (ValueError,IndexError,KeyError,OSError,sp.CalledProcessError) as ex:
        sys.exit(str(ex))
