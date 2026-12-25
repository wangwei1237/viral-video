"""Normalized, project-local ledger. Every query is scoped to the active episode."""
import json,os,time,tempfile
from pathlib import Path
from viral_video.storage.database import connect,encode,decode,lock

def export(path,value):
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
        json.dump(value,f,ensure_ascii=False,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(path)

def restore(path):
    ep=path.parent
    key=(ep.name,)
    with connect(ep) as db:
        row=db.execute('SELECT body FROM state WHERE episode=? AND id=1',key).fetchone()
        if not row: return json.loads(path.read_text()) if path.exists() else {}
        st=decode(ep,row[0])
        if st.pop('_normalized',False):
            st['jobs']={s:decode(ep,b) for s,b in db.execute('SELECT shot,body FROM jobs WHERE episode=?',key)}
            st['submissions']=[decode(ep,b) for b, in db.execute('SELECT body FROM reservations WHERE episode=? ORDER BY seq',key)]
            st['attempt_counts']={}
            for sid,k,n in db.execute('SELECT shot,fingerprint,n FROM counts WHERE episode=?',key):
                st['attempt_counts'].setdefault(sid,{})[k]=n
    if not path.exists() or json.loads(path.read_text())!=st: export(path,st)
    return st

def commit(path,state,plans=None,*,candidates=None):
    ep=path.parent
    e=ep.name
    with connect(ep) as db:
        db.execute('BEGIN IMMEDIATE')
        meta={k:v for k,v in state.items() if k not in ('jobs','submissions','attempt_counts')}
        db.execute('INSERT OR REPLACE INTO state VALUES (?,1,?)',(e,encode(ep,dict(meta,_normalized=True))))
        for sid,j in state.get('jobs',{}).items():
            db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?)',(e,sid,encode(ep,j)))
            if plans and sid in plans:
                db.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?)',
                           (e,j['task'],sid,j['model'],encode(ep,plans[sid]),'RESERVED',None,'{}',time.time()))
            elif j.get('task') and not j.get('pending'):
                phase='FAILED' if j.get('failed') else ('REVIEW' if j.get('needs_review') else 'ACCEPT')
                db.execute('UPDATE tasks SET phase=? WHERE episode=? AND id=?',(phase,e,j['task']))
        for i,b in enumerate(state.get('submissions',[])):
            db.execute('INSERT OR REPLACE INTO reservations VALUES(?,?,?)',(e,i,encode(ep,b)))
        for sid,counts in state.get('attempt_counts',{}).items():
            db.executemany('INSERT OR REPLACE INTO counts VALUES(?,?,?,?)',[(e,sid,k,n) for k,n in counts.items()])
        if candidates is not None:
            replace_rows(db,ep,'shots_state.json',candidates)
    export(path,state)
    if candidates is not None: artifacts(ep/'shots_state.json')

def replace_rows(db,ep,kind,value):
    key=(ep.name,kind)
    db.execute('DELETE FROM artifacts WHERE episode=? AND kind=?',key)
    db.executemany('INSERT INTO artifacts VALUES(?,?,?,?)',[(*key,k,encode(ep,v)) for k,v in value.items()])
    db.execute('INSERT OR REPLACE INTO exports VALUES(?,?,1)',key)

def save_artifacts(path,value):
    ep=path.parent
    key=(ep.name,path.name)
    with connect(ep) as db:
        db.execute('BEGIN IMMEDIATE')
        replace_rows(db,ep,path.name,value)
    if not path.exists() or json.loads(path.read_text())!=value: export(path,value)
    with connect(ep) as db:
        db.execute('UPDATE exports SET dirty=0 WHERE episode=? AND kind=?',key)

def artifacts(path):
    ep=path.parent
    key=(ep.name,path.name)
    with connect(ep) as db:
        flag=db.execute('SELECT dirty FROM exports WHERE episode=? AND kind=?',key).fetchone()
        if flag:
            value={k:decode(ep,b) for k,b in db.execute('SELECT shot,body FROM artifacts WHERE episode=? AND kind=?',key)}
    if not flag:
        value=json.loads(path.read_text()) if path.exists() else {}
        if value: save_artifacts(path,value)
    elif flag[0] or not path.exists():
        export(path,value)
        with connect(ep) as db: db.execute('UPDATE exports SET dirty=0 WHERE episode=? AND kind=?',key)
    elif json.loads(path.read_text())!=value:
        raise ValueError(f'Conflicting export {path.name}. Back up changes before repairing the snapshot.')
    return value

def task(ep,task_id):
    with connect(ep) as db:
        row=db.execute('SELECT plan,phase,remote,details FROM tasks WHERE episode=? AND id=?',(ep.name,task_id)).fetchone()
    if not row: raise ValueError('Unknown task')
    return decode(ep,row[0]),row[1],row[2],decode(ep,row[3])

def claim(ep,task_id):
    with connect(ep) as db:
        if db.execute("UPDATE tasks SET phase='RUNNING' WHERE episode=? AND id=? AND phase='RESERVED'",(ep.name,task_id)).rowcount!=1:
            raise ValueError('Task already claimed')

def record_task(provider,stage,data,details=None):
    root=os.environ.get('VIRAL_EP')
    if root:
        ep=Path(root)
        with connect(ep) as db:
            db.execute('INSERT INTO events VALUES (?,?,?,?,?,?)',(ep.name,time.time(),os.getenv('VIRAL_SHOT'),provider,stage,encode(ep,data)))
            if stage=='video' and data.get('task_id') and os.getenv('VIRAL_TASK'):
                db.execute("UPDATE tasks SET phase='SUBMITTED',remote=?,details=? WHERE episode=? AND id=?",
                           (str(data['task_id']),encode(ep,details or {}),ep.name,os.environ['VIRAL_TASK']))

def events(ep):
    with connect(ep) as db:
        return [dict(time=t,shot=s,provider=p,stage=k,detail=decode(ep,d)) for t,s,p,k,d in db.execute(
            'SELECT ts,shot,provider,stage,data FROM events WHERE episode=? ORDER BY rowid',(ep.name,))]

def attempt(ep,sid,task_id):
    with connect(ep) as db:
        row=db.execute('SELECT body FROM artifacts WHERE episode=? AND kind=? AND shot=?',
                       (ep.name,'shots_state.json',sid)).fetchone()
    if not row: return None
    return next((a for a in reversed(decode(ep,row[0])['attempts']) if a.get('task')==task_id),None)

def publish(ep,task_id,sid,attempt):
    """Persist one task's result and metadata before projecting any snapshot."""
    path=ep/'shots_state.json'
    with lock(path):
        data=artifacts(path)
        entry=data.setdefault(sid,dict(shot_id=sid,attempts=[]))
        if any(a.get('task')==task_id for a in entry['attempts']): raise ValueError('Duplicate task result')
        entry['attempts'].append(attempt)
        accepted=attempt.get('review',{}).get('verdict')=='ACCEPT'
        if accepted:
            entry.update(winner_version=attempt['version'],winner_path=str(ep/'clips'/(sid+'.mp4')))
        with connect(ep) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT OR REPLACE INTO artifacts VALUES(?,?,?,?)',(ep.name,path.name,sid,encode(ep,entry)))
            if attempt['status']=='SUCCEEDED':
                db.execute("UPDATE tasks SET phase='COLLECTED' WHERE episode=? AND id=?",(ep.name,task_id))
            db.execute('INSERT OR REPLACE INTO exports VALUES(?,?,1)',(ep.name,path.name))
        artifacts(path)
