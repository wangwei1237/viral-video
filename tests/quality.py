"""Exercise public commands only, with synthetic local review/repair providers."""
import sys,os,tempfile,json,subprocess as sp
from pathlib import Path
from gates import accept
V=Path(os.getenv('TEST_VIRAL_DIR',Path(__file__).resolve().parents[1]/'plugins/viral-video/skills/viral-video'))
with tempfile.TemporaryDirectory() as folder:
    base=Path(folder).resolve()
    project=base/'projects/fixture'
    ep=project/'episode-001'
    ep.mkdir(parents=True)
    conf=base/'.config/viral-video'
    conf.mkdir(parents=True)
    env=dict(HOME=str(base),PATH=os.environ['PATH'],UV_CACHE_DIR=os.environ.get('UV_CACHE_DIR',str(Path.home()/'.cache/uv')),UV_OFFLINE='1')
    def put(f,data): f.write_text(json.dumps(data))
    def call(*args,fail=False):
        result=sp.run([V/'scripts/viral','fixture',*args],cwd=base,env=env,capture_output=True,text=True,timeout=45)
        assert bool(result.returncode)==fail,(args,result.stderr[-500:])
        return result.stdout
    def get(*args): return json.loads(call(*args))
    plan=project/'creative_plan.json'
    data=dict(duration=6,primary='drama',secondary=['cinematic'],style_id='y2k-tv-commercial',dialogue=False,narration=False,subtitles=False,production_mode='drama',allow_empty_assets=True,allow_empty_assets_reason='fixture')
    criteria=set()
    for mode in ('drama','cinematic','commercial','atmospheric','documentary','educational'):
        put(plan,dict(data,primary=mode,secondary=[]))
        policy=get('criteria')
        assert all('mode.'+mode in row and 'style.y2k-tv-commercial' in row for row in policy.values())
        criteria.update(policy)
    assert len(criteria)==22
    put(plan,data)
    ticket=get('finish','creative',plan)
    assert ticket['status']=='PENDING' and 'mode.cinematic' in ticket['criteria']
    assert get('resume')['stages']['script']['status']=='BLOCKED'
    result=base/'result.json'
    put(result,dict(id=ticket['id'],verdict='PASS',evidence={}))
    call('assess','creative',result,fail=True)
    put(result,dict(id=ticket['id'],verdict='PASS',evidence={k:'Checked '+k for k in ticket['criteria']}))
    put(plan,dict(data,duration=7))
    call('assess','creative',result,fail=True)
    accept(call,ep,'creative',plan)
    script=ep/'script.md'
    script.write_text('scene A: wrong\nscene B: unchanged')
    adapter=base/'adapter.py'
    adapter.write_text("""import json,sys
from pathlib import Path
p=json.load(sys.stdin)
t=p['request']
if Path('offline').exists(): sys.exit(8)
if p['stage']=='continuity':
    assert 'END_OF_LONG_PROMPT' in t['prompt']
    print(json.dumps(dict(text='[S01-001] conflict')))
    sys.exit()
path=Path(t['files'][0])
if p['stage']=='repair':
    print(json.dumps(dict(file=str(path),before='wrong',after='wrong!' if Path('loop').exists() else 'correct')))
else:
    bad='wrong' in path.read_text()
    print(json.dumps(dict(id=t['id'],verdict='REWORK' if bad else 'PASS',evidence={k:'Checked '+k for k in t['criteria']},
        fixes=[dict(target='scene A',problem='wrong',change='correct')] if bad else [])))
""")
    put(conf/'providers.json',dict(adapters=dict(local=dict(command=[sys.executable,str(adapter)],capabilities=['quality','repair','continuity']))))
    put(conf/'preferences.json',dict(quality=dict(reviewer='local',repair='local')))
    (base/'offline').touch()
    assert get('finish','script',script)['status']=='ERROR'
    assert get('resume')['stages']['scene']['status']=='BLOCKED'
    (base/'offline').unlink()
    assert get('finish','script',script)['status']=='PASS'
    assert script.read_text()=='scene A: correct\nscene B: unchanged'
    assert [x['status'] for x in get('history','script')][-4:]==['PENDING','REWORK','PENDING','PASS']
    assert get('resume')['stages']['scene']['status']=='READY'
    (base/'loop').touch()
    script.write_text('wrong again')
    assert get('finish','script',script)['status']=='ESCALATED'
    assert script.read_text()=='wrong!! again'
    assert get('resume')['stages']['scene']['status']=='BLOCKED'
    scene=ep/'scenes/scene-01.json'
    scene.parent.mkdir()
    put(scene,dict(scene=dict(id='S01',name='Sky',description='fixture'),shots=[dict(id='S01-001',scene='S01',kind='t2v',duration=3,prompt='Blue sky '*50+'END_OF_LONG_PROMPT',use_prev_last_frame_as_first=False)]))
    scene.with_suffix('.md').write_text('sky')
    put(ep/'production_plan.json',dict(services=dict(continuity='local')))
    call('compile')
    assert json.loads((ep/'continuity.json').read_text())['status']=='REWORK'
    (base/'offline').touch()
    call('compile')
    assert json.loads((ep/'continuity.json').read_text())['status']=='ERROR'
    assert not get('audit')['accepted']
    print('PASS 22 stage policies, six modes, Y2K, evidence, stale results, error, bounded repair, continuous review, long prompt')
