"""No credentials. Real renderer graph with two test CLI adapters in an isolated home."""
import json, os, sys, subprocess as sp, tempfile, shutil
from pathlib import Path

SOURCE=Path(os.getenv('TEST_VIRAL_DIR',Path(__file__).resolve().parents[1]/'plugins/viral-video/skills/viral-video'))
def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value))

def main(tmp, sync=False):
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
elif d['stage']=='review': Path('unexpected-review').touch()
elif d['stage']=='image':
    Path('image.args').write_text(json.dumps(p))
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=green:s=180x320','-frames:v','1',str(Path(p['directory'])/(p['name']+'.png'))],check=True)
    print('{}')
elif d['stage']=='speech':
    with open('speeches','a') as log: log.write('x')
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','anullsrc','-t','1',p['output']],check=True)
    print('{}')
else: print(json.dumps(dict(text='OK')))
""")
    put(cfg,dict(defaults=dict(image='red',speech='blue',continuity='red'),priority=dict(video=['red','blue']),
                  adapters={color:dict(command=[sys.executable,str(adapter),color],capabilities=['video','review','image','speech','text','continuity'],
                                       features=(['first_frame'] if color=='blue' else []) + (['audio_ref','beat_sync'] if sync else [])) for color in ['red','blue']}))
    from gates import advance,accept
    def ready(target='render'): advance(call,ep,plan,target)
    assert json.loads(call('check'))['ok']
    call('scaffold','episode','--init')
    data=dict(duration=6,primary='documentary',secondary=[],dialogue=False,narration=True,subtitles=False,production_mode='narration',allow_empty_assets=True,allow_empty_assets_reason='Abstract fixture')
    plan=root/'creative_plan.json'
    put(plan,data)
    ids=['S01-001','S01-002']
    scene=ep/'scenes/scene-01.json'
    put(scene,dict(scene=dict(id='S01',name='Sky',description='Colorful sky'),
                   shots=[dict(id=x,scene='S01',kind='t2v',duration=3,prompt='Blue sky',role='narration',narration_text='Shared line',use_prev_last_frame_as_first=False) for x in ids]))
    scene.with_suffix('.md').write_text('# Sky')
    prod=ep/'production_plan.json'
    put(prod,dict(video='auto',requirements={},services=dict(review='red')))
    if sync:
        put(plan,dict(data,narration=False,production_mode='drama',primary='drama'))
        source=ep/'master.wav'
        sp.run(['ffmpeg','-v','error','-f','lavfi','-i','sine=duration=6',source],check=True)
        shots=json.loads(scene.read_text())
        for sh in shots['shots']:
            sh.update(kind='r2v',role='drama')
            del sh['narration_text']
        put(scene,shots)
        call('compile')
        call('media','slice-audio',source,'--storyboard',ep/'storyboard.json','--out-dir',ep/'refs','--crossfade','0.2')
        for sh in shots['shots']:
            sh.update(audio_sync='refs/'+sh['id']+'_sync.wav',sync=dict(primary='beat'))
        put(scene,shots)
        put(ep/'mix_plan.json',dict(bgm=str(source),replace_clip_audio=True,bgm_loop=False))
    call('compile')
    ready('animatic')
    call('storyboard','animatic','--generate','--shots-per-image','1')
    call('storyboard','animatic','--confirm')
    ready()
    if not sync: assert json.loads(call('estimate'))['tts']['estimated_chars']==22
    if sync:
        settings=json.loads(cfg.read_text())
        for adapter_cfg in settings['adapters'].values():
            adapter_cfg['features'].remove('beat_sync')
        put(cfg,settings)
        call('estimate',fail=True)
        for adapter_cfg in settings['adapters'].values():
            adapter_cfg['features'].append('beat_sync')
        put(cfg,settings)
    pid=json.loads(call('estimate'))['plan_id']
    call('render','--with-review','--plan-id',pid,fail=True)
    # Multi-batch render without --with-review must still emit render-result.json once all shots are rendered (RETRY_REVIEW)
    pid_s1=json.loads(call('estimate','--shot',ids[0]))['plan_id']
    r1=json.loads(call('render','--shot',ids[0],'--plan-id',pid_s1))
    assert 'receipt' not in r1 and not (ep/'render-result.json').exists()
    pid_s2=json.loads(call('estimate','--shot',ids[1]))['plan_id']
    r2=json.loads(call('render','--shot',ids[1],'--plan-id',pid_s2))
    assert r2.get('receipt') and (ep/'render-result.json').is_file()
    assert not (tmp/'unexpected-review').exists()
    stages=json.loads(call('resume'))['stages']
    assert stages['render']['status']=='READY' and stages['review']['status']=='BLOCKED'
    for sid in ids:
        call('judge',sid,'1','8.5','Fixture matches blue sky composition')
    if sync:
        ready('review')
        missing=json.loads(call('finish','review',ep/'render-result.json'))
        assert missing['status']=='REWORK' and 'sync-preview' in str(missing)
        for sid in ids:
            result=json.loads(call('sync-preview',sid))
            assert result['report']['content_status']=='PENDING'
            put(ep/'sync_reports'/(sid+'.assessment.json'),dict(
                preview_sha256=result['report']['preview_sha256'],verdict='PASS',
                timing='Fixture 0s onset',mouth='No visible performers',identity='No cast in fixture',
                accent='No spoken audio',delivery='Continuous test tone'))
        ready('editing')
        call('stitch',fail=True)
        call('stitch','--crossfade','0.2')
        times=json.loads(next((ep/'final').glob('*.shots.json')).read_text())
        assert abs(times[1]['start']-2.8)<.001
        accept(call,ep,'editing',next((ep/'final').glob('*.mp4')))
        call('viewer')
        assert 'S01-001.assessment.json' in (ep/'viewer.html').read_text()
        print('PASS sync preview, explicit assessment, viewer and shared clock')
        return
    ready('editing')
    call('stitch',fail=True)
    assert not (tmp/'speeches').exists()
    call('stitch','--synthesize-missing')
    ready('editing')
    call('stitch')
    assert (tmp/'speeches').read_text()=='x'
    assert len(list((ep/'speech-cache').glob('*.wav')))==1
    assert all(seg['voice_sha256'] for seg in json.loads(next((ep/'final').glob('*.shots.json')).read_text()))
    print('PASS documentary automatic narration, two shots and two edits with a single speech request')

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d: main(Path(d))
