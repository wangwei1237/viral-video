"""Run independent chains concurrently. Each worker consumes one reserved plan."""
import json,os,subprocess,sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from viral_video.storage import ledger
from viral_video.adapters import routing


WORKER=Path(__file__).resolve().parents[2]/'viral_video/application/worker.py'

def dispatch(ep,task,p,frame):
    env=dict(os.environ,VIRAL_TASK=task,VIRAL_SHOT=p['id'],VIRAL_SERVICES=json.dumps({'review':p['review']}))
    if frame: env['VIRAL_FIRST_FRAME']=frame
    else: env.pop('VIRAL_FIRST_FRAME',None)
    subprocess.run(['uv','run',str(WORKER)],env=env,check=True,stdout=subprocess.DEVNULL,
                   timeout=routing.worker_timeout(p['provider']))
    last=ledger.attempt(ep,p['id'],task)
    if not last or (last.get('review') or {}).get('verdict') in ('REJECT','ERROR'): return None
    return last.get('last_frame_path')

def execute(ep,tasks,concurrency):
    groups=[]
    for sid,task in tasks.items():
        p=ledger.task(ep,task)[0]
        if not p['predecessor']: groups.append([])
        elif not groups or groups[-1][-1][1]['id']!=p['predecessor']: raise ValueError('Invalid chain')
        groups[-1].append((task,p))
    def chain(group):
        frame=None
        for task,p in group:
            if p['predecessor'] and (not frame or not Path(frame).is_file()): break
            try: frame=dispatch(ep,task,p,frame)
            except (OSError,ValueError,subprocess.SubprocessError) as exc:
                print(p['id'],type(exc).__name__,file=sys.stderr)
                break
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        list(pool.map(chain,groups))
    return [sid for sid,task in tasks.items() if ledger.task(ep,task)[1]=='RESERVED']
