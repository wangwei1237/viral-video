"""Portable installer and preflight dependency checker. No model calls or credentials."""
import argparse
import glob
import hashlib
import os
import shlex
import shutil
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit('Python 3.10+ required')

repo = Path(__file__).resolve().parents[1]
home = Path.home()
data = Path(os.environ.get('VIRAL_HOME', home / '.local/share/viral-video')).expanduser().absolute()
targets = {
    'antigravity': '.gemini/config/skills',
    'codex': '.agents/skills',
    'claude': '.claude/skills',
    'cursor': '.cursor/skills',
    'gemini': '.gemini/skills',
}
marker = '.viral-managed'
API_KEY_ENVS = ('DASHSCOPE_API_KEY', 'BAILIAN_API_KEY', 'ARK_API_KEY', 'VOLCENGINE_API_KEY')
BAILIAN_CLI_SPEC = os.environ.get('VIRAL_BAILIAN_CLI_SPEC', 'bailian-cli')


def _prepend_runtime_path() -> None:
    extra = [str(data / 'venv/bin'), str(data / 'bin'), str(home / '.local/bin')]
    parts = os.environ.get('PATH', '').split(os.pathsep)
    os.environ['PATH'] = os.pathsep.join([*extra, *[p for p in parts if p and p not in extra]])


_prepend_runtime_path()


def run(*cmd):
    sp.run(list(map(str, cmd)), check=True)


def _probe(*cmd) -> str:
    try:
        return sp.check_output(list(map(str, cmd)), stderr=sp.STDOUT, text=True, timeout=20)
    except (OSError, sp.SubprocessError):
        return ''


def find_bl() -> str | None:
    direct = shutil.which('bl')
    if direct and os.access(direct, os.X_OK):
        return direct
    candidates = [
        data / 'bin/bl',
        *[Path(p) for p in sorted(glob.glob(str(home / '.nvm/versions/node/*/bin/bl')))],
        home / '.bun/bin/bl',
        home / '.local/bin/bl',
        home / 'Library/pnpm/bl',
        Path('/opt/homebrew/bin/bl'),
        Path('/usr/local/bin/bl'),
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def find_chrome() -> bool:
    chrome_env = os.getenv('CHROME_PATH')
    if chrome_env and Path(chrome_env).is_file():
        return True
    mac_chrome = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    if mac_chrome.is_file():
        return True
    return any(shutil.which(c) for c in ('chromium', 'google-chrome', 'chromium-browser'))


def inspect_env(*, require_curl: bool = False) -> dict:
    _prepend_runtime_path()
    required = {
        'git': bool(shutil.which('git')),
        'ffmpeg': bool(shutil.which('ffmpeg')),
        'ffprobe': bool(shutil.which('ffprobe')),
    }
    if require_curl:
        required['curl'] = bool(shutil.which('curl'))
    required['Pillow'] = bool(_probe('python3', '-c', 'import PIL; print(PIL.__version__)').strip())
    required['FFmpeg libass'] = (
        ' ass ' in _probe('ffmpeg', '-hide_banner', '-filters') if required['ffmpeg'] else False
    )

    bl_path = find_bl()
    openai_path = shutil.which('openai')
    openai_help = _probe(openai_path, 'images', '--help') if openai_path else ''
    openai_images_ok = bool(openai_path) and ('generate' in openai_help and 'edit' in openai_help)

    node_ok = bool(shutil.which('node')) and _probe('node', '-p', 'typeof WebSocket').strip() == 'function'
    api_keys = [k for k in API_KEY_ENVS if os.getenv(k)]

    return {
        'ok': all(required.values()),
        'required': required,
        'missing_required': [k for k, v in required.items() if not v],
        'providers': {
            'bl': bool(bl_path),
            'openai': bool(openai_path),
            'openai_images': openai_images_ok,
            'api_keys': api_keys,
        },
        'optional': {
            'node': bool(shutil.which('node')),
            'node22': node_ok,
            'npm': bool(shutil.which('npm')),
            'chrome': find_chrome(),
            'curl': bool(shutil.which('curl')),
        },
    }


def _needs_deps(report: dict) -> list[str]:
    missing: list[str] = []
    req = report['required']
    if not req['ffmpeg'] or not req['ffprobe']:
        missing.append('ffmpeg')
    if not req['Pillow']:
        missing.append('Pillow')
    if not report['optional']['node']:
        missing.append('node')
    if not report['providers']['openai']:
        missing.append('openai')
    if not report['providers']['bl']:
        missing.append('bl')
    return missing


def _try_optional_install(label: str, *cmd) -> None:
    try:
        run(*cmd)
    except (OSError, sp.SubprocessError) as exc:
        print(f'WARNING: optional dependency install failed for {label}: {exc}', file=sys.stderr)


def deps():
    _prepend_runtime_path()
    data.mkdir(parents=True, exist_ok=True)
    os.environ['HOMEBREW_NO_AUTO_UPDATE'] = '1'
    os.environ['HOMEBREW_NO_INSTALL_UPGRADE'] = '1'
    brew = shutil.which('brew')
    if brew:
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            print('Installing missing required dependency via Homebrew: ffmpeg')
            run(brew, 'install', 'ffmpeg')
        if not shutil.which('node'):
            print('Installing missing optional dependency via Homebrew: node')
            _try_optional_install('node', brew, 'install', 'node')
        if not shutil.which('openai'):
            print('Installing missing optional provider CLI via Homebrew: openai')
            _try_optional_install('openai', brew, 'install', '--cask', 'openai')
    if not find_bl() and shutil.which('npm'):
        print(f'Installing missing optional provider CLI via npm: {BAILIAN_CLI_SPEC}')
        _try_optional_install('bl', 'npm', 'install', '--prefix', data, '-g', BAILIAN_CLI_SPEC)
    py = data / 'venv/bin/python3'
    has_pil = sp.run(['python3', '-c', 'import PIL'], stdout=sp.DEVNULL, stderr=sp.DEVNULL).returncode == 0
    if not has_pil:
        created_venv = False
        if not py.exists():
            print(f'Creating isolated Python venv: {data / "venv"}')
            try:
                run(sys.executable, '-m', 'venv', data / 'venv')
                created_venv = True
            except sp.CalledProcessError:
                print('Hint: On Debian/Ubuntu install python3-venv first (sudo apt install python3-venv).', file=sys.stderr)
                raise
        if sp.run([str(py), '-c', 'import PIL'], stderr=sp.DEVNULL).returncode:
            print('Installing Pillow into isolated venv...')
            try:
                run(py, '-m', 'pip', 'install', 'Pillow>=10,<13')
            except sp.CalledProcessError:
                if created_venv:
                    shutil.rmtree(data / 'venv', ignore_errors=True)
                raise
    _prepend_runtime_path()


def print_remediation(report: dict) -> None:
    missing = report['missing_required']
    prov = report['providers']
    if not missing and (prov['bl'] or prov['openai'] or prov['api_keys']):
        return
    print('\nDependency remediation hints:', file=sys.stderr)
    if sys.platform == 'darwin':
        if any(k in missing for k in ('ffmpeg', 'ffprobe', 'FFmpeg libass')):
            print('  - FFmpeg (with libass): brew install ffmpeg', file=sys.stderr)
        if 'git' in missing:
            print('  - Git: xcode-select --install  (or: brew install git)', file=sys.stderr)
        if 'curl' in missing:
            print('  - curl: brew install curl', file=sys.stderr)
        if not prov['openai']:
            print('  - OpenAI CLI (optional/default image): brew install --cask openai', file=sys.stderr)
    else:
        if any(k in missing for k in ('git', 'ffmpeg', 'ffprobe', 'FFmpeg libass', 'curl')):
            print('  - System tools (Debian/Ubuntu): sudo apt install -y git curl python3-venv ffmpeg fontconfig fonts-noto-cjk', file=sys.stderr)
        if not prov['openai']:
            print('  - OpenAI CLI (optional/default image): https://developers.openai.com/api/reference/cli', file=sys.stderr)
    if 'FFmpeg libass' in missing:
        print('  - FFmpeg libass missing: switch to an FFmpeg build compiled with --enable-libass', file=sys.stderr)
    if 'Pillow' in missing:
        print('  - Pillow: ensure python3-venv is installed, then rerun ./install.sh deps', file=sys.stderr)
    if not prov['bl']:
        print('  - Bailian CLI (optional/default TTS & video): npm install -g bailian-cli  (or: curl -fsSL https://bailian.aliyun.com/cli/install.sh | bash)', file=sys.stderr)


def doctor(*, require_curl: bool = False) -> bool:
    report = inspect_env(require_curl=require_curl)
    for label, passed in report['required'].items():
        print('OK' if passed else 'MISSING', label)

    prov = report['providers']
    print('Optional: bl', 'available' if prov['bl'] else 'not installed')
    if prov['openai']:
        if prov['openai_images']:
            print('Optional: openai available (images generate/edit verified)')
        else:
            print('WARNING: openai found in PATH, but `openai images generate/edit` check failed (ensure official OpenAI CLI is installed)')
    else:
        print('Optional: openai not installed')

    if not prov['bl'] and not prov['openai'] and not prov['api_keys']:
        print('WARNING: No model provider CLI (bl / openai) or provider API key detected; install at least one before video production.')

    opt = report['optional']
    if not opt['node22'] or not opt['chrome']:
        print('Optional: Node 22+ / Chrome missing; Y2K uses simplified fallback')
    print('Check only the selected provider credentials separately.')
    if not report['ok']:
        print_remediation(report)
    return report['ok']


def ensure_dependencies(*, auto_install: bool = True, require_curl: bool = False) -> bool:
    """Check required tools and provider CLIs before install; install missing items first when enabled."""
    report = inspect_env(require_curl=require_curl)
    missing = _needs_deps(report)
    if auto_install and missing:
        print('Preflight detected missing dependencies/CLIs:', ', '.join(missing))
        print('Installing missing dependencies before skill/plugin installation...')
        deps()
    return doctor(require_curl=require_curl)


def digest(path):
    h = hashlib.sha256()
    for f in sorted(path.rglob('*')):
        if f.is_file() and f.name != marker and '__pycache__' not in f.parts and f.name != '.DS_Store':
            h.update(str(f.relative_to(path)).encode() + b'\0' + f.read_bytes())
    return h.hexdigest()


def replace(src, dst, *, replace_unmanaged: bool = False):
    if dst.is_symlink():
        sys.exit(f'Refusing symlink: {dst}')
    old = None
    if dst.is_dir() and (dst / marker).is_file() and (dst / marker).read_text() == digest(src) == digest(dst):
        print('Current:', dst)
        return
    if dst.exists():
        if not dst.is_dir():
            sys.exit(f'Not a directory: {dst}')
        if not replace_unmanaged and (not (dst / marker).is_file() or (dst / marker).read_text() != digest(dst)):
            sys.exit(f'Local/unmanaged files: {dst}. Review first, then --replace to back up and replace.')
        old = dst.parent.parent / 'viral-video-backups' / str(time.time_ns()) / dst.name
        old.parent.mkdir(parents=True, exist_ok=True)
        dst.rename(old)
        print('Backup:', old)
    try:
        src.rename(dst)
    except Exception:
        if old:
            old.rename(dst)
        raise


def install(agent, *, replace_unmanaged: bool = False):
    dst = home / targets[agent] / 'viral-video'
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        new = Path(tmp) / 'skill'
        shutil.copytree(
            repo / 'plugins/viral-video/skills/viral-video',
            new,
            ignore=shutil.ignore_patterns('__pycache__', '.DS_Store', 'projects', '*.db', '*.log', '.env', '*.pyc'),
        )
        p = new / 'SKILL.md'
        p.write_text(p.read_text().replace('"${VIRAL_SKILL_DIR:?请提供当前 SKILL.md 所在目录}"', shlex.quote(str(dst))))
        (new / marker).write_text(digest(new))
        replace(new, dst, replace_unmanaged=replace_unmanaged)
    print('Installed:', dst)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['install', 'upgrade', 'doctor', 'deps'], nargs='?', default='install')
    parser.add_argument('--agent', default='all', choices=['all', *targets])
    parser.add_argument('--replace', action='store_true')
    parser.add_argument('--with-deps', action='store_true', help='Install missing dependencies before installing skill (default for install)')
    parser.add_argument('--skip-deps', action='store_true', help='Skip preflight dependency checks and auto-installation during install')
    args = parser.parse_args()

    if args.with_deps and args.skip_deps:
        parser.error('Cannot combine --with-deps and --skip-deps')

    # v1 ran manage.py install directly after pulling, even for upgrade --with-deps.
    # An old launcher cannot convey intent, so never mutate dependencies in that case.
    if args.action == 'install' and not os.getenv('VIRAL_ACTION'):
        print('Legacy launcher: skill-only migration. Use ./install.sh for new installations.')
        args.action = 'upgrade'
        os.environ['VIRAL_ACTION'] = 'apply'

    if args.action == 'upgrade' and os.environ.get('VIRAL_ACTION') != 'apply':
        if args.with_deps or args.skip_deps:
            parser.error('upgrade only updates viral-video. Run ./install.sh deps separately.')
        if sys.argv[1] != 'upgrade':
            parser.error('Place upgrade before options')
        run('git', '-C', repo, 'pull', '--ff-only')
        os.environ['VIRAL_ACTION'] = 'apply'
        os.execv(sys.executable, [sys.executable, '-B', __file__, *sys.argv[1:]])

    agents = []
    if args.action in ('install', 'upgrade'):
        agents = list(targets) if args.agent == 'all' else [args.agent]
        if args.action == 'upgrade':
            agents = [a for a in agents if (home / targets[a] / 'viral-video' / marker).is_file()]
            if not agents:
                sys.exit('No managed installation found. Use ./install.sh install --agent NAME first.')
        for a in agents:
            dest = home / targets[a] / 'viral-video'
            if dest.is_symlink():
                sys.exit(f'Refusing symlink: {dest}')
            if dest.exists() and not args.replace and (not (dest / marker).is_file() or (dest / marker).read_text() != digest(dest)):
                sys.exit(f'Local/unmanaged files: {dest}. Review first, then --replace to back up and replace.')

    if args.action == 'doctor':
        sys.exit(0 if doctor() else 1)

    if args.action == 'deps':
        if not ensure_dependencies(auto_install=True):
            sys.exit('Preflight failed. Required dependencies are still missing.')
        return

    if args.action == 'install':
        if not args.skip_deps:
            if not ensure_dependencies(auto_install=True):
                sys.exit('Preflight failed. No agent skill files written.')
        else:
            doctor()

    if args.action in ('install', 'upgrade'):
        for a in agents:
            install(a, replace_unmanaged=args.replace)


if __name__ == '__main__':
    main()
