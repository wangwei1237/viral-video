"""Portable installer. No model calls or credentials."""
import argparse,hashlib,json,os,shlex,shutil,subprocess as sp,sys,tempfile,time
from pathlib import Path
if sys.version_info < (3,10): sys.exit('Python 3.10+ required')
repo=Path(__file__).resolve().parents[1]
home=Path.home()
data=Path(os.environ.get('VIRAL_HOME',home/'.local/share/viral-video')).expanduser().absolute()
spark=data/'spark-video'
pin='11589d4336a0f2e04e5ee262a797b3dbe5f87cfd'
targets={'antigravity':'.gemini/config/skills','codex':'.agents/skills','claude':'.claude/skills','cursor':'.cursor/skills','gemini':'.gemini/skills'}
marker='.viral-managed'
os.environ['PATH']=os.pathsep.join(map(str,[data/'venv/bin',data/'bin',home/'.local/bin',os.environ['PATH']]))
def run(*cmd):
    sp.run(list(map(str,cmd)),check=True)
def digest(path):
    h=hashlib.sha256()
    for f in sorted(path.rglob('*')):
        if f.is_file() and f.name!=marker and '__pycache__' not in f.parts and f.name!='.DS_Store':
            h.update(str(f.relative_to(path)).encode()+b'\0'+f.read_bytes())
    return h.hexdigest()
def replace(src,dst):
    if dst.is_symlink(): sys.exit(f'Refusing symlink: {dst}')
    old=None
    if dst.is_dir() and (dst/marker).is_file() and (dst/marker).read_text()==digest(src)==digest(dst):
        print("Current:",dst)
        return
    if dst.exists():
        if not dst.is_dir(): sys.exit(f'Not a directory: {dst}')
        if not args.replace and (not (dst/marker).is_file() or (dst/marker).read_text()!=digest(dst)):
            sys.exit(f'Local/unmanaged files: {dst}. Review first, then --replace to back up and replace.')
        old=dst.parent.parent/'viral-video-backups'/str(time.time_ns())/dst.name
        old.parent.mkdir(parents=True,exist_ok=True)
        dst.rename(old)
        print('Backup:',old)
    try: src.rename(dst)
    except Exception:
        if old: old.rename(dst)
        raise
def install(agent):
    dst=home/targets[agent]/'viral-video'
    dst.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        new=Path(tmp)/'skill'
        shutil.copytree(repo/'plugins/viral-video/skills/viral-video',new,ignore=shutil.ignore_patterns('__pycache__','.DS_Store'))
        p=new/'SKILL.md'
        p.write_text(p.read_text().replace('"${VIRAL_SKILL_DIR:?请提供当前 SKILL.md 所在目录}"',shlex.quote(str(dst))))
        (new/marker).write_text(digest(new))
        replace(new,dst)
    print('Installed:',dst)
def deps():
    data.mkdir(parents=True,exist_ok=True)
    os.environ["HOMEBREW_NO_AUTO_UPDATE"]="1"
    os.environ["HOMEBREW_NO_INSTALL_UPGRADE"]="1"
    brew=shutil.which('brew')
    for tool,formula in [('uv','uv'),('ffmpeg','ffmpeg'),('node','node'),('openai','openai')]:
        if not shutil.which(tool) and brew:
            run(brew,'install',*(['--cask'] if tool=='openai' else []),formula)
    if not shutil.which('bl') and shutil.which('npm'):
        run('npm','install','--prefix',data,'-g','bailian-cli@2.27.0')
    py=data/'venv/bin/python3'
    if not py.exists(): run(sys.executable,'-m','venv',data/'venv')
    if sp.run([py,'-c','import PIL'],stderr=sp.DEVNULL).returncode:
        run(py,'-m','pip','install','Pillow>=10,<13')
    if 'SPARK_VIDEO_SKILL_DIR' in os.environ or spark.exists() or spark.is_symlink():
        print('Keeping existing spark-video dependency')
        return
    patch=(repo/'tools/spark-compat.json').read_bytes()
    version=pin+hashlib.sha256(patch).hexdigest()
    with tempfile.TemporaryDirectory(dir=data) as tmp:
        new=Path(tmp)/'spark'
        run('git','clone','-q','--no-checkout','https://github.com/JohnKeating1997/spark-video.git',new)
        run('git','-C',new,'checkout','-q','--detach',pin)
        shutil.rmtree(new/'.git')
        for name,spec in json.loads(patch).items():
            f=new/name
            if hashlib.sha256(f.read_bytes()).hexdigest()!=spec['sha256']: sys.exit('Unexpected upstream: '+name)
            lines=f.read_text().splitlines(True)
            for i,j,add in reversed(spec['edits']): lines[i:j]=[add]
            f.write_text(''.join(lines))
        (new/'.revision').write_text(version)
        (new/marker).write_text(digest(new))
        new.rename(spark)
def doctor():
    ok=True
    def check(label,passed):
        nonlocal ok
        print('OK' if passed else 'MISSING',label)
        ok=ok and bool(passed)
    def probe(*cmd):
        try: return sp.check_output(cmd,stderr=sp.STDOUT,text=True,timeout=20)
        except (OSError,sp.SubprocessError): return ''
    for name in ['git','uv','ffmpeg','ffprobe','bl','openai']: check(name,shutil.which(name))
    check('Pillow',probe('python3','-c','import PIL; print(PIL.__version__)'))
    check('FFmpeg libass',' ass ' in probe('ffmpeg','-hide_banner','-filters'))
    for action in ('generate','edit'): check('openai images '+action,'--prompt' in probe('openai','images',action,'--help'))
    s=Path(os.getenv('SPARK_VIDEO_SKILL_DIR',spark))
    check('HappyWan adapter',(s/'scripts/providers/bl.py').exists() and 'SPARK_VIDEO_BL_MODEL' in (s/'scripts/providers/bl.py').read_text())
    if (s/'scripts/doctor.sh').is_file():
        with tempfile.TemporaryDirectory() as tmp:
            check('spark-video quick doctor',sp.run([s/'scripts/doctor.sh','--quick','--json'],cwd=tmp,stdout=sp.DEVNULL).returncode==0)
    if not probe('node','-p','typeof WebSocket').strip()=='function' or not (Path(os.getenv('CHROME_PATH','/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')).is_file() or shutil.which('chromium') or shutil.which('google-chrome')):
        print('Optional: Node 22+ / Chrome missing; Y2K uses simplified fallback')
    print('Check provider access separately: openai auth status, bl auth login')
    return ok
parser=argparse.ArgumentParser()
parser.add_argument('action',choices=['install','upgrade','doctor','deps'],nargs='?',default='install')
parser.add_argument('--agent',default='all',choices=['all',*targets])
parser.add_argument('--replace',action='store_true')
parser.add_argument('--with-deps',action='store_true')
args=parser.parse_args()
# v1 ran manage.py install directly after pulling, even for upgrade --with-deps.
# An old launcher cannot convey intent, so never mutate dependencies in that case.
if args.action=='install' and not os.getenv('VIRAL_ACTION'):
    print('Legacy launcher: skill-only migration. Use ./install.sh for new installations.')
    args.action='upgrade'
    os.environ['VIRAL_ACTION']='apply'
if args.action=='upgrade' and os.environ.get('VIRAL_ACTION')!='apply':
    if args.with_deps: parser.error('upgrade only updates viral-video. Run ./install.sh deps separately.')
    if sys.argv[1]!='upgrade': parser.error('Place upgrade before options')
    run('git','-C',repo,'pull','--ff-only')
    os.environ['VIRAL_ACTION']='apply'
    os.execv(sys.executable,[sys.executable,'-B',__file__,*sys.argv[1:]])
if args.action in ('install','upgrade'):
    agents=list(targets) if args.agent=='all' else [args.agent]
    if args.action=='upgrade':
        agents=[a for a in agents if (home/targets[a]/'viral-video'/marker).is_file()]
        if not agents: sys.exit('No managed installation found. Use ./install.sh install --agent NAME first.')
    for a in agents:
        dest=home/targets[a]/'viral-video'
        if dest.is_symlink(): sys.exit(f'Refusing symlink: {dest}')
        if dest.exists() and not args.replace and (not (dest/marker).is_file() or (dest/marker).read_text()!=digest(dest)):
            sys.exit(f'Local/unmanaged files: {dest}. Review first, then --replace to back up and replace.')
if args.action=='doctor':
    sys.exit(0 if doctor() else 1)
if args.action=='deps' or (args.action=='install' and args.with_deps):
    deps()
if args.action!='upgrade':
    ready=doctor()
    if not ready and (args.action=='deps' or args.with_deps):
        sys.exit('Preflight failed. No agent skill files written.')
if args.action in ('install','upgrade'):
    for a in agents: install(a)
