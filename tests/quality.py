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
        assert {k for k,v in policy.items() if 'audio_sync' in v} == set(policy) & {'voice','sound','storyboard','compile','review','editing','quality'}
        assert 'AUDIO.md' in (V/'modes'/mode/'MODE.md').read_text()
        camera_stages={'storyboard','compile','animatic','review','editing','quality'}
        assert {k for k,v in policy.items() if 'camera' in v} == camera_stages
        pack=V/'modes'/mode
        mode_rule=json.loads((pack/'quality.json').read_text())
        selection={'storyboard','compile','render','review','quality'}
        assert {k for k,v in policy.items() if 'model_choice' in v} == selection
        assert all(mode_rule['model_choice'] in policy[k]['mode.'+mode] for k in selection)
        focus=mode_rule['camera']
        assert (pack/'CAMERA.md').is_file() and 'CAMERA.md' in (pack/'MODE.md').read_text()
        assert all(focus in policy[k]['mode.'+mode] for k in camera_stages)
        criteria.update(policy)
    assert len(criteria)==22
    put(plan,data)
    mixed=get('criteria')['storyboard']
    assert '仅辅助段落' in mixed['mode.cinematic'] and '主模式' in mixed['mode.drama']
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
with open('advice_calls','a') as f: print(p['stage'],file=f)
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
    for cmd in ('workflow','resume','criteria','audit'):
        call(cmd)
    assert get('finish','script',script)['status']=='PENDING'
    assert not (base/'advice_calls').exists()
    call('advise','script','quality',fail=True)
    assert get('resume')['stages']['scene']['status']=='BLOCKED'
    (base/'offline').unlink()
    put(result,get('advise','script','quality')['suggestion'])
    assert get('assess','script',result)['status']=='REWORK'
    assert get('advise','script','repair')['suggestion']['after']=='correct'
    assert script.read_text()=='scene A: wrong\nscene B: unchanged'
    script.write_text('scene A: correct\nscene B: unchanged')
    call('advise','script','repair',fail=True)
    # Missing file or unknown advisor in preferences must fail cleanly
    put(conf/'preferences.json',dict(quality=dict(reviewer='missing_advisor',repair='local')))
    call('advise','script','quality',fail=True)
    put(conf/'preferences.json',dict(quality=dict(reviewer='local',repair='local')))
    script.unlink()
    call('advise','script','repair',fail=True)
    script.write_text('scene A: correct\nscene B: unchanged')
    accept(call,ep,'script',script)
    assert get('resume')['stages']['scene']['status']=='READY'
    scene=ep/'scenes/scene-01.json'
    scene.parent.mkdir()
    (project/'lore.md').write_text('---\ncamera_language: 全程推进环绕拍摄\n---\n',encoding='utf-8')
    put(scene,dict(scene=dict(id='S01',name='Sky',description='fixture'),shots=[dict(id='S01-001',scene='S01',kind='t2v',duration=3,animatic_prompt='中景缓推蓝天',prompt='Blue sky '*50+'END_OF_LONG_PROMPT',use_prev_last_frame_as_first=False)]))
    scene.with_suffix('.md').write_text('sky')
    # --with-continuity must fail when continuity route is still default 'agent'
    call('compile','--with-continuity',fail=True)
    put(ep/'production_plan.json',dict(services=dict(continuity='local')))
    call('compile')
    assert json.loads((ep/'continuity.json').read_text())['status']=='PENDING'
    call('compile','--with-continuity')
    cont_prompt=(ep/'continuity_prompt.txt').read_text(encoding='utf-8')
    assert '180度空间轴线' in cont_prompt and 'use_prev_last_frame_as_first' in cont_prompt
    cont_data=json.loads((ep/'continuity.json').read_text())
    assert cont_data['status']=='REWORK'
    assert any('camera_language' in w for w in cont_data['warnings'])
    assert any('animatic_prompt' in w for w in cont_data['warnings'])
    (base/'offline').touch()
    call('compile','--with-continuity')
    assert json.loads((ep/'continuity.json').read_text())['status']=='ERROR'
    assert not get('audit')['accepted']
    print('PASS 22 stage policies, six modes, Y2K, evidence, stale results, error, explicit advice, continuous review, long prompt')
