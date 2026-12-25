"""Manage exactly one plugin, without invoking dependency managers."""
import argparse, hashlib, json, os, plistlib, shutil, subprocess as sp
import sys, tempfile, zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
URL='https://github.com/wangwei1237/viral-video.git'
RAW='https://raw.githubusercontent.com/wangwei1237/viral-video/main/'
NAME='viral-video'
MARKET=NAME+'-market'
ID=NAME+'@'+MARKET
CLIENTS={'antigravity':'agy','claude':'claude','codex':'codex'}

def run(*args, capture=False):
    return sp.run(args,check=True,timeout=240,stdin=sp.DEVNULL,text=True,
                  stdout=sp.PIPE if capture else None).stdout

def query(*args):
    return json.loads(run(*args,'--json',capture=True))

def catalog(agent):
    if agent=='claude':
        rows=query('claude','plugin','marketplace','list')
    else:
        rows=query('codex','plugin','marketplace','list')['marketplaces']
    for row in rows:
        if row['name']==MARKET:
            origin=row.get('url') or row.get('marketplaceSource',{}).get('source')
            if origin not in [URL,URL[:-4],'wangwei1237/viral-video']:
                raise ValueError(f'{MARKET} already points to another source')
            return True
    return False

def installed(agent):
    if agent=='antigravity':
        rows=query('agy','plugin','list') or []
        return next((r for r in rows if r['name']==NAME),None)
    if agent=='claude':
        return next((r for r in query('claude','plugin','list') if r['id']==ID and r.get('scope')=='user'),None)
    rows=query('codex','plugin','list','-m',MARKET)['installed']
    return next((r for r in rows if r['pluginId']==ID),None)

def restore_executables(plugin):
    from distribution import EXECUTABLES
    for name in EXECUTABLES:
        (plugin/'skills/viral-video'/name).chmod(0o755)

def agy_install(current):
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        revision=run('git','ls-remote','--exit-code',URL,'refs/heads/main',capture=True).split()[0]
        pinned=RAW.removesuffix('main/')+revision+'/'
        def get(name):
            return sp.check_output(['curl','-fsSL','--max-time','60',pinned+name])
        entry=json.loads(get('.antigravity-plugin/marketplace.json'))['plugins'][0]
        path='dist/viral-video-'+entry['version']+'.zip'
        if entry['name']!=NAME or entry['source']['url']!=RAW+path:
            raise ValueError('Unexpected catalog entry')
        if current and current['version']==entry['version']: return
        data=get(path)
        if hashlib.sha256(data).hexdigest()!=entry['source']['sha256']:
            raise ValueError('Archive digest mismatch')
        archive=tmp/'plugin.zip'
        archive.write_bytes(data)
        plugin=tmp/NAME
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                if '..' in Path(item.filename).parts or not item.filename.startswith(('skills/viral-video/','.antigravity-plugin/')):
                    raise ValueError(item.filename)
            z.extractall(plugin)
        meta=json.loads((plugin/'.antigravity-plugin/plugin.json').read_text())
        if meta['name']!=NAME or meta['version']!=entry['version']: raise ValueError('Invalid archive')
        restore_executables(plugin)
        run('agy','plugin','validate',str(plugin),'--strict')
        run('agy','plugin','install',str(plugin))
        if (installed('antigravity') or {}).get('version')!=entry['version']:
            raise ValueError('Antigravity version mismatch')

def sync(agent,action):
    if agent!='antigravity' and not catalog(agent):
        if action!='install':
            print(agent,'marketplace absent, skipping')
            return
        run(agent,'plugin','marketplace','add',URL)
    current=installed(agent)
    if action=='status':
        print(agent,current and current.get('version') or 'not installed')
        return
    if action=='upgrade' and (not current or not current.get('enabled',True)):
        print(agent,'not installed or disabled, skipping')
        return
    if agent=='antigravity':
        agy_install(current)
    elif agent=='claude':
        run('claude','plugin','marketplace','update',MARKET)
        run('claude','plugin','update' if current else 'install',ID)
    else:
        run('codex','plugin','marketplace','upgrade',MARKET)
        run('codex','plugin','add',ID)
    row=installed(agent)
    if not row: raise ValueError('Installation not found: '+agent)
    print(agent,NAME,row.get('version'))

def schedule(agent,action):
    if sys.platform!='darwin': sys.exit('macOS LaunchAgent only. On Linux schedule marketplace.sh upgrade with cron.')
    label='io.github.wangwei1237.viral-video.'+agent
    file=Path.home()/'Library/LaunchAgents'/(label+'.plist')
    domain='gui/'+str(os.getuid())
    dest=Path.home()/'.local/share/viral-video-updater'/agent
    if action=='auto-off':
        if file.exists():
            if sp.run(['launchctl','print',domain+'/'+label],stdout=sp.DEVNULL).returncode==0:
                run('launchctl','bootout',domain+'/'+label)
            file.unlink()
        return
    if file.exists(): sys.exit('Already configured. Use auto-off before changing.')
    dest.mkdir(parents=True,exist_ok=True)
    file.parent.mkdir(parents=True,exist_ok=True)
    # Schedule a fixed copy; refreshing the skill never replaces updater code.
    shutil.copyfile(__file__,dest/'native.py')
    shutil.copyfile(Path(__file__).with_name('distribution.py'),dest/'distribution.py')
    env={'PATH':':'.join(p for p in os.environ['PATH'].split(':') if p.startswith('/')),'GIT_TERMINAL_PROMPT':'0'}
    spec=dict(Label=label,ProgramArguments=[sys.executable,'-B',str(dest/'native.py'),'upgrade','--agent',agent],
              StartInterval=86400,EnvironmentVariables=env,StandardOutPath=str(dest/'out.log'),StandardErrorPath=str(dest/'error.log'))
    file.write_bytes(plistlib.dumps(spec))
    try: run('launchctl','bootstrap',domain,str(file))
    except Exception:
        file.unlink()
        raise
    print('Daily update:',file)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['install','upgrade','status','auto-on','auto-off'])
    parser.add_argument('--agent',choices=[*CLIENTS,'all'],default='all')
    args=parser.parse_args()
    if args.action.startswith('auto-'):
        schedule(args.agent,args.action)
    else:
        failed=[]
        seen=False
        for a,cli in CLIENTS.items():
            if args.agent not in (a,'all'): continue
            if not shutil.which(cli):
                if args.agent!='all': sys.exit('Missing '+cli)
                continue
            seen=True
            try: sync(a,args.action)
            except (ValueError,OSError,sp.SubprocessError,KeyError,zipfile.BadZipFile) as e:
                print(a,e,file=sys.stderr)
                failed.append(a)
        if not seen: sys.exit('No supported client CLI found')
        if failed: sys.exit('Failed: '+', '.join(failed))
