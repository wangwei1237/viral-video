"""Public command boundary. Media workers are internal implementation details."""
import json,os,sys,subprocess
from pathlib import Path
BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(BASE.parent))
from viral_video.core.context import bind
from viral_video.core.env import load_pwd_dotenv

def run(module,args,isolated=False):
    path=BASE/(module+'.py')
    argv=['uv','run',str(path)] if isolated else [sys.executable,'-B',str(path)]
    os.execvp(argv[0],[*argv,*args])

def main(name,command,*args):
    load_pwd_dotenv()
    ctx=bind(name,'preview' if command=='preview' else 'production')
    entry=[BASE.parent/'scripts/viral',name]
    if command=='gate':
        if args[:1]!=('check',) or len(args)<2: raise ValueError('gate check STAGE')
        stage={'final':'delivery'}.get(args[1],args[1])
        from viral_video.application.workflow import progress
        states=progress()
        ok=all(s['status']=='DONE' for s in states.values()) if stage=='all' else states[stage]['status']=='DONE'
        print(json.dumps(dict(passed=ok,stages=states)))
        return 0 if ok else 1
    if command=='storyboard':
        if args[:1]==('estimate',): command,args='estimate',args[1:]
        elif args[:1]==('compile',): command,args='compile',args[1:]
        else:
            if 'animatic' in args and '--generate' in args:
                from viral_video.application.workflow import require
                require('animatic')
            run('creation/storyboard',args,True)
    if command=='viewer':
        if (ctx.episode/'storyboard.json').exists():
            subprocess.run([*entry,'status'],check=False,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        run('presentation/viewer',args)
    if command=='scaffold': run('creation/scaffold',args,True)
    if command=='asset-check': run('quality/asset_check',[str(ctx.project),'--episode',os.environ['VIRAL_EPISODE'],*args])
    utilities={'media':'media/media_prep','motion':'media/kenburns','subtitles':'media/subtitle_designer',
               'plan':'domain/plan','style':'domain/style','verify':'quality/verify'}
    if command in utilities: run(utilities[command],args)
    if command in ('compile','select','render','stitch','status','review','judge','adopt','recover','resolve-task','capabilities'):
        run('application/production',[command,*args])
    if command=='preview':
        if not args or args[0] not in ('image','edit','speech','music','sound','text','asr','search','continuity'):
            raise ValueError('Choose an isolated service to preview')
        command='run'
    run('application/workflow',[command,*args])

if __name__=='__main__':
    if len(sys.argv)<3: sys.exit('viral PROJECT COMMAND [args]')
    try: sys.exit(main(*sys.argv[1:]))
    except (KeyError,ValueError,OSError,subprocess.SubprocessError) as exc: sys.exit(str(exc))
