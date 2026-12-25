"""Upgrade, isolation, path binding, portability and concurrent cross-episode writes."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,os,sqlite3,sys,tempfile,subprocess
V=Path(os.getenv('TEST_VIRAL_DIR',Path(__file__).resolve().parents[1]/'plugins/viral-video/skills/viral-video'))
sys.path.insert(0,str(V))
from viral_video.storage import ledger
from viral_video.storage import database as storage
with tempfile.TemporaryDirectory() as d:
    base=Path(d).resolve()
    project=base/'projects/fixture'
    episodes=[project/f'episode-{i:03}' for i in range(1,5)]
    for ep in episodes[:2]:
        ep.mkdir(parents=True)
        db=sqlite3.connect(ep/'production.db')
        db.execute('CREATE TABLE jobs(shot TEXT PRIMARY KEY,body TEXT)')
        db.execute('INSERT INTO jobs VALUES(?,?)',('S01',json.dumps(dict(name=ep.name))))
        db.execute('CREATE TABLE state(id INTEGER PRIMARY KEY,body TEXT)')
        db.execute('INSERT INTO state VALUES(1,?)',(json.dumps(dict(_normalized=True)),))
        db.commit()
        db.close()
    def exercise(ep):
        file=ep/'production_state.json'
        state=ledger.restore(file)
        if ep in episodes[:2]:
            assert state['jobs']['S01']['name']==ep.name
            assert (ep/'before-v2/production.sqlite.bak').is_file()
        for n in range(4):
            ledger.commit(file,dict(jobs={'S01':dict(note=ep.name)},submissions=[dict(seconds=n)]))
        ledger.save_artifacts(ep/'shot_registry.json',{'S01':[dict(path=str(ep/'v.mp4'))]})
        assert ledger.restore(file)['jobs']['S01']['note']==ep.name
    with ThreadPoolExecutor(4) as pool: list(pool.map(exercise,episodes))
    assert not (episodes[3]/'production.db').exists()
    with ledger.connect(episodes[0]) as conn:
        assert conn.execute('SELECT COUNT(*) FROM jobs').fetchone()==(4,)
        assert conn.execute('SELECT COUNT(*) FROM imports').fetchone()==(2,)
        assert conn.execute('PRAGMA integrity_check').fetchone()==('ok',)
        assert str(project) not in str(conn.execute('SELECT body FROM artifacts').fetchall())
    moved=project.rename(base/'moved')
    storage.relocate(moved,project)
    for ep in episodes:
        new=moved/ep.name
        assert ledger.artifacts(new/'shot_registry.json')['S01'][0]['path']==str(new/'v.mp4')
    env=dict(os.environ)
    env.pop('VIRAL_PROJECTS_DIR',None)
    def command(cwd,*args):
        return subprocess.run([V/'scripts/viral','moved',*args],cwd=cwd,capture_output=True,env=env)
    (moved/'creative_plan.json').write_text('{}')
    assert json.loads(command(new,'paths').stdout)['database']==str(moved/'production.db')
    assert command(V,'resume').returncode!=0
    bad=base/'bad/episode-001'
    bad.mkdir(parents=True)
    (bad/'production.db').write_bytes(b'broken')
    try: ledger.events(bad)
    except sqlite3.DatabaseError: pass
    else: raise AssertionError('Invalid source imported')
    assert (bad/'production.db').read_bytes()==b'broken'
print('PASS storage migration, isolation, concurrency, relocation, skill write guard and rollback')

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve()
    ep=root/'projects/p/episode-001'
    ep.mkdir(parents=True)
    old=ep/'production.db'
    db=sqlite3.connect(old)
    db.execute('CREATE TABLE state(id INTEGER PRIMARY KEY,body TEXT)')
    db.execute('INSERT INTO state VALUES(1,?)',(json.dumps(dict(legacy=123)),))
    db.commit()
    db.close()
    env=dict(os.environ,VIRAL_PROJECTS_DIR=str(root/'projects'))
    for _ in range(2):
        subprocess.check_output([V/'scripts/viral','p','migrate'],cwd=root,env=env)
    assert not old.exists() and (ep/'before-v2/original.sqlite.bak').exists()
    assert ledger.restore(ep/'production_state.json')['legacy']==123
    assert len(list(root.rglob('production.db')))==1
print('PASS idempotent explicit archive and one active production database')
