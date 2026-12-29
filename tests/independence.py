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
if d['stage']=='video' and Path('async').exists():
    with open('submits','a') as log: log.write('x')
    print(json.dumps(dict(task_id='only-one')))
elif d['stage']=='collect':
    assert p['task_id']=='only-one'
    if not Path('ready').exists(): sys.exit(5)
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=s=180x320:d=3',p['out_path']],check=True)
    print('{}')
elif d['stage']=='video':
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
                                       features=['audio_ref'] if color=='blue' else []) for color in ['red','blue']}))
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
                   shots=[dict(id=x,scene='S01',kind='t2v',duration=3,prompt='Blue sky',use_prev_last_frame_as_first=False) for x in ids]))
    scene.with_suffix('.md').write_text('# Sky')
    prod=ep/'production_plan.json'
    put(prod,dict(video='auto',requirements={ids[1]:['audio_ref']},services=dict(review='red')))
    for mode in ('drama','cinematic','educational','commercial','atmospheric','documentary'):
        put(plan,dict(data,primary=mode))
        assert 'delivery' in json.loads(call('workflow'))
    put(plan,data)
    assert json.loads(call('resume'))['ready']==['creative','research']
    put(tmp/'voice.json',dict(text='test',voice='test',output=str(tmp/'voice.wav')))
    call('run','speech',tmp/'voice.json',fail=True)
    call('preview','speech',tmp/'voice.json')
    assert (tmp/'voice.wav').stat().st_size>100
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
    assert json.loads(call('estimate'))['models']==dict(zip(ids,['red','blue']))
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
    call('render','--plan-id','changed',fail=True)
    def retry(sid,fail=False):
        args=['--shot',sid,'--retry']
        pid=json.loads(call('estimate',*args))['plan_id']
        return call('render',*args,'--plan-id',pid,fail=fail)
    preview=json.loads(call('estimate','--with-review'))
    call('render','--with-review','--plan-id',preview['plan_id'],'--concurrency','2')
    report=json.loads(call('status'))
    assert all(row['status']=='ACCEPT' for row in report['shots'])
    assert {r['detail'].get('task_id') for r in report['events']} >= {'test-red','test-blue'}
    assert json.loads(call('render'))['submitted']==False
    ready('editing')
    call('stitch')
    call('viewer','--no-open')
    assert (ep/'viewer.html').is_file()
    assert list((ep/'final').glob('*.mp4'))
    pp=json.loads(prod.read_text())
    pp['requirements'][ids[0]]=['audio_ref']
    put(prod,pp)
    call('compile')
    assert json.loads(call('status'))['shots'][0]['status']=='STALE'
    call('stitch',fail=True)
    del pp['requirements'][ids[0]]
    put(prod,pp)
    call('select',ids[0],'blue')
    selected=json.loads(prod.read_text())
    selected['services']['review']='agent'
    put(prod,selected)
    call('compile')
    assert json.loads(call('status'))['shots'][0]['status']=='STALE'
    ready()
    retry(ids[0])
    call('stitch',fail=True)
    call('judge',ids[0],'1','8','old',fail=True)
    call('judge',ids[0],'2','8','fixture')
    assert json.loads(call('status'))['shots'][0]['status']=='ACCEPT'
    selected['services']['review']='red'
    selected['models'][ids[0]]='auto'
    put(prod,selected)
    call('compile')
    ready()
    retry(ids[0])
    call('render','--shot',ids[0],'--retry','--dry-run',fail=True)
    conf=json.loads(cfg.read_text())
    for item in conf['adapters'].values():
        item['async']=True
        item['capabilities'].append('collect')
    put(cfg,conf)
    (tmp/'async').touch()
    retry(ids[1],fail=True)
    assert json.loads(call('status'))['shots'][1]['status']=='UNRESOLVED'
    call('recover',ids[1],fail=True)
    (tmp/'ready').touch()
    result=json.loads(call('recover',ids[1]))
    assert not result['submitted'] and result['review']=='PENDING'
    call('recover',ids[1],fail=True)
    call('judge',ids[1],str(result['version']),'8','fixture')
    assert (tmp/'submits').read_text()=='x'
    assert json.loads(call('status'))['shots'][1]['status']=='ACCEPT'
    (ep/'shots_state.json').unlink()
    assert json.loads(call('status'))['shots'][1]['status']=='ACCEPT'
    assert (ep/'shots_state.json').exists()
    print('PASS frozen plan, interrupted task recovery, one submission and database replay')
    print('PASS independent skill, six workflows, receipts, actual compile/graph/estimate/animatic, two adapters, routing, parallel jobs, events, approval hashes, judge, viewer, speech and stitch')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp: main(Path(tmp))
