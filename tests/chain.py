"""No credentials. Real renderer graph with two test CLI adapters in an isolated home."""
import json, os, sys, subprocess as sp, tempfile, shutil
from pathlib import Path

SOURCE=Path(os.getenv('TEST_VIRAL_DIR',Path(__file__).resolve().parents[1]/'plugins/viral-video/skills/viral-video'))
def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value))

def main(tmp):
    skill=tmp/'test skill'
    shutil.copytree(SOURCE,skill)
    assert len(list(skill.rglob('SKILL.md')))==1
    root=tmp/'projects/project'
    ep=root/'episode-001'
    cfg=tmp/'providers.json'
    env=dict(PYTHONPATH=str(Path(__import__('PIL').__file__).parents[1]),PATH=os.environ['PATH'],HOME=str(tmp),UV_CACHE_DIR=os.getenv('UV_CACHE_DIR',str(Path.home()/'.cache/uv')),
             UV_OFFLINE='1',VIRAL_PROVIDERS_FILE=str(cfg),VIRAL_SKILL_DIR='/unavailable',VIRAL_HOME=str(tmp/'empty'))
    def call(*args,fail=False):
        result=sp.run([skill/'scripts/viral','project',*args],env=env,cwd=tmp,capture_output=True,text=True,timeout=60)
        assert bool(result.returncode)==fail,(args,result.stdout[-600:],result.stderr[-900:])
        return result.stdout
    adapter=tmp/'test.py'
    adapter.write_text("""import sys,subprocess,json
from pathlib import Path
d=json.load(sys.stdin)
p=d['request']
if d['stage']=='video':
    Path(sys.argv[1]+'.args').write_text(json.dumps(p))
    assert p['media'] and p['kind']=='r2v'
    subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','color=c='+sys.argv[1]+':s=180x320:r=30:d=3','-c:v','libx264',p['out_path']],check=True)
    print(json.dumps(dict(model=sys.argv[1],task_id='test-'+sys.argv[1])))
elif d['stage']=='review': print(json.dumps(dict(score=8,critique='fixture')))
elif d['stage']=='image':
    Path('image.args').write_text(json.dumps(p))
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=green:s=180x320','-frames:v','1',str(Path(p['directory'])/(p['name']+'.png'))],check=True)
    print('{}')
elif d['stage']=='speech':
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','anullsrc','-t','1',p['output']],check=True)
    print('{}')
else: print(json.dumps(dict(text='OK')))
""")
    put(cfg,dict(defaults=dict(image='red',speech='blue',continuity='red'),priority=dict(video=['red','blue']),
                  adapters={color:dict(command=[sys.executable,str(adapter),color],capabilities=['video','review','image','speech','text','continuity'],
                                       features=['first_frame'] if color=='blue' else []) for color in ['red','blue']}))
    from gates import advance,accept
    def ready(target='render'): advance(call,ep,plan,target)
    assert json.loads(call('check'))['ok']
    call('scaffold','episode','--init')
    data=dict(duration=6,primary='cinematic',secondary=[],dialogue=False,narration=False,subtitles=False,production_mode='drama',allow_empty_assets=True,allow_empty_assets_reason='Abstract fixture')
    plan=root/'creative_plan.json'
    put(plan,data)
    ids=['S01-001','S01-002']
    scene=ep/'scenes/scene-01.json'
    put(scene,dict(scene=dict(id='S01',name='Sky',description='Colorful sky'),
                   shots=[dict(id=x,scene='S01',kind='t2v',duration=3,prompt='Blue sky',use_prev_last_frame_as_first=x==ids[1]) for x in ids]))
    scene.with_suffix('.md').write_text('# Sky')
    prod=ep/'production_plan.json'
    put(prod,dict(video='auto',requirements={ids[1]:['first_frame']},services=dict(review='red')))
    for mode in ('drama','cinematic','educational','commercial','atmospheric','documentary'):
        put(plan,dict(data,primary=mode))
        assert 'delivery' in json.loads(call('workflow'))
    put(plan,data)
    assert json.loads(call('resume'))['ready']==['creative','research']
    accept(call,ep,'creative',plan)
    assert json.loads(call('resume'))['ready']==['research']
    put(plan,dict(data,duration=7))
    assert json.loads(call('resume'))['ready']==['creative','research']
    put(plan,data)
    call('compile')
    call('storyboard','validate')
    call('storyboard','graph')
    call('storyboard','estimate')
    ready('animatic')
    call('storyboard','animatic','--generate','--shots-per-image','1')
    call('storyboard','animatic','--confirm')
    audit=json.loads(call('models','audit'))
    assert not audit['submitted'] and audit['decision_required']
    match=json.loads(call('models','match','--shot',ids[0]))
    assert match['shots'][ids[0]]==audit['shots'][ids[0]]
    assert 'candidates' in match['shots'][ids[0]]
    assert json.loads(call('models','describe','mmx_video'))['limits']['audios']==3
    assert len(json.loads(call('models','compare','happywan','wan30')))==2
    assert not (ep/'shots_state.json').exists()
    estimate=json.loads(call('estimate'))
    assert estimate['models']==dict(zip(ids,['red','blue']))
    for sid,key in estimate['models'].items():
        assert key in audit['shots'][sid]['compatible']
        assert estimate['decisions'][sid]['profile']==key
        assert 'model_id' in estimate['decisions'][sid]
    panel=ep/'storyboard-panels/S01-001.png'
    buf=panel.read_bytes()
    panel.write_bytes(buf+b'x')
    assert json.loads(call('estimate'))['needs_animatic']
    panel.write_bytes(buf)
    assert json.loads((tmp/'image.args').read_text())['size']=='9:16'
    call('run','render',fail=True)
    call('render',fail=True)
    assert not (ep/'shots_state.json').exists()
    ready()
    assert json.loads(call('render','--failed-only'))['targets']==[]
    pid=json.loads(call('estimate','--with-review'))['plan_id']
    call('render','--with-review','--plan-id',pid,'--concurrency','2')
    stages=json.loads(call('resume'))['stages']
    assert stages['render']['status']=='READY' and stages['review']['status']=='BLOCKED'
    report=json.loads(call('status'))
    assert all(row['status']=='ACCEPT' for row in report['shots'])
    assert {r['detail'].get('task_id') for r in report['events']} >= {'test-red','test-blue'}
    assert json.loads(call('render'))['submitted']==False
    ready('editing')
    call('stitch','--crossfade','0.2')
    clock=json.loads(next((ep/'final').glob('*.shots.json')).read_text())
    assert abs(clock[0]['end']-clock[1]['start']-.2)<1e-6
    call('viewer','--no-open')
    assert (ep/'viewer.html').is_file()
    assert list((ep/'final').glob('*.mp4'))
    args=json.loads((tmp/'blue.args').read_text())
    assert Path(args['extra']['first_frame_url']).is_file()
    master=next((ep/'final').glob('*.mp4'))
    call('run','delivery',master,fail=True)
    accept(call,ep,'editing',master)
    call('run','timeline',master)
    accept(call,ep,'timeline',tmp/'timeline.json')
    call('run','subtitle',master)
    accept(call,ep,'subtitle',tmp/'resolved_style.json')
    accept(call,ep,'quality',master)
    fake=tmp/'alternate.mp4'
    shutil.copyfile(master,fake)
    call('run','delivery',fake,fail=True)
    call('run','delivery',master)
    accept(call,ep,'delivery',tmp/'final.mp4')
    assert json.loads(call('audit'))['accepted']
    (tmp/'final_clean.mp4').write_bytes(b'changed')
    assert not json.loads(call('audit'))['accepted']
    print('PASS strict first frame, crossfade, complete gated production through dual delivery, tamper detection')
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d: main(Path(d))
