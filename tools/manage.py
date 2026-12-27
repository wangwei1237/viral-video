"""Portable installer, preflight dependency checker, and configurable vendor CLI manager."""
import argparse
import glob
import hashlib
import json
import os
import re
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
API_KEY_ENVS = (
    'DASHSCOPE_API_KEY',
    'BAILIAN_API_KEY',
    'ARK_API_KEY',
    'VOLCENGINE_API_KEY',
    'MINIMAX_API_KEY',
)

VENDOR_CLI_ORDER = ('bl', 'openai', 'mmx', 'arkcli')
VENDOR_CLIS = {
    'bl': {
        'label': '阿里云百炼 CLI (bailian-cli via npm)',
        'method': 'npm',
        'spec_env': 'VIRAL_BAILIAN_CLI_SPEC',
        'default_spec': 'bailian-cli',
        'extra_args': (),
        'hint': 'npm install -g bailian-cli  (or: curl -fsSL https://bailian.aliyun.com/cli/install.sh | bash)',
    },
    'openai': {
        'label': 'OpenAI CLI (openai cask via Homebrew)',
        'method': 'brew_cask',
        'spec_env': '',
        'default_spec': 'openai',
        'extra_args': (),
        'hint': 'brew install --cask openai' if sys.platform == 'darwin' else 'https://developers.openai.com/api/reference/cli',
    },
    'mmx': {
        'label': 'MiniMax CLI (mmx-cli via npm)',
        'method': 'npm',
        'spec_env': 'VIRAL_MMX_CLI_SPEC',
        'default_spec': 'mmx-cli',
        'extra_args': (),
        'hint': 'npm install -g mmx-cli',
    },
    'arkcli': {
        'label': '火山引擎方舟 CLI (@volcengine/ark-cli via npm)',
        'method': 'npm',
        'spec_env': 'VIRAL_ARKCLI_SPEC',
        'default_spec': '@volcengine/ark-cli',
        'extra_args': ('--include=optional', '--ignore-scripts'),
        'hint': 'npm install -g @volcengine/ark-cli --include=optional',
    },
}
CLI_ALIASES = {
    'bl': 'bl',
    'bailian': 'bl',
    'aliyun': 'bl',
    'dashscope': 'bl',
    'openai': 'openai',
    'mmx': 'mmx',
    'minimax': 'mmx',
    'arkcli': 'arkcli',
    'ark': 'arkcli',
    'volc': 'arkcli',
    'volc_ark': 'arkcli',
    'volcengine': 'arkcli',
}


def _prepend_runtime_path() -> None:
    extra = [
        str(data / 'venv/bin'),
        str(data / 'bin'),
        str(home / '.local/bin'),
        str(home / '.npm-global/bin'),
        str(home / '.local/share/arkcli-npm/volc/bin'),
    ]
    parts = os.environ.get('PATH', '').split(os.pathsep)
    # Only append global user prefixes when PATH contains standard system dirs (preserves isolated test PATHs)
    if not ({'/usr/bin', '/bin'} & set(parts)):
        extra = [str(data / 'venv/bin'), str(data / 'bin')]
    os.environ['PATH'] = os.pathsep.join([*extra, *[p for p in parts if p and p not in extra]])


_prepend_runtime_path()


def run(*cmd):
    sp.run(list(map(str, cmd)), check=True)


def _probe(*cmd) -> str:
    try:
        return sp.check_output(list(map(str, cmd)), stderr=sp.STDOUT, text=True, timeout=20)
    except (OSError, sp.SubprocessError):
        return ''


def find_vendor_cli(name: str) -> str | None:
    direct = shutil.which(name)
    if direct and os.access(direct, os.X_OK):
        return direct
    parts = set((os.environ.get('PATH') or '').split(os.pathsep))
    if not ({'/usr/bin', '/bin'} & parts):
        cand = data / 'bin' / name
        return str(cand) if cand.is_file() and os.access(cand, os.X_OK) else None
    candidates = [
        data / 'bin' / name,
        home / '.npm-global/bin' / name,
        *[Path(p) for p in sorted(glob.glob(str(home / f'.local/share/bailian-cli/versions/*/{name}')), reverse=True)],
        home / '.local/share/arkcli-npm/volc/bin' / name,
        home / '.local/share/arkcli-npm/byteplus/bin' / name,
        home / '.local/bin/.arkcli-managed' / name,
        home / '.local/bin' / name,
        *[Path(p) for p in sorted(glob.glob(str(home / f'.nvm/versions/node/*/bin/{name}')))],
        home / '.bun/bin' / name,
        home / 'Library/pnpm' / name,
        Path('/opt/homebrew/bin') / name,
        Path('/usr/local/bin') / name,
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def find_bl() -> str | None:
    return find_vendor_cli('bl')


def find_chrome() -> bool:
    chrome_env = os.getenv('CHROME_PATH')
    if chrome_env and Path(chrome_env).is_file():
        return True
    mac_chrome = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    if mac_chrome.is_file():
        return True
    return any(shutil.which(c) for c in ('chromium', 'google-chrome', 'chromium-browser'))


def parse_cli_selection(raw: str) -> list[str]:
    """Parse user vendor CLI selection string (names, aliases, 1-based indices, 'all', or 'none')."""
    text = raw.strip().lower()
    if not text:
        return []
    tokens = [t for t in re.split(r'[\s,;]+', text) if t]
    if tokens in (['all'], ['*'], ['a']):
        return list(VENDOR_CLI_ORDER)
    if tokens in (['none'], ['0'], ['skip'], ['n'], ['no']):
        return []
    chosen: list[str] = []
    for tok in tokens:
        if tok in ('all', '*'):
            for k in VENDOR_CLI_ORDER:
                if k not in chosen:
                    chosen.append(k)
            continue
        if tok in ('none', '0', 'skip'):
            if len(tokens) > 1:
                raise ValueError("Cannot combine 'none' with specific vendor CLIs")
            return []
        if tok.isdigit():
            idx = int(tok) - 1
            if 0 <= idx < len(VENDOR_CLI_ORDER):
                key = VENDOR_CLI_ORDER[idx]
                if key not in chosen:
                    chosen.append(key)
                continue
        mapped = CLI_ALIASES.get(tok)
        if mapped:
            if mapped not in chosen:
                chosen.append(mapped)
            continue
        valid = ', '.join([*VENDOR_CLI_ORDER, 'all', 'none'])
        raise ValueError(f"Unknown vendor CLI {tok!r}. Valid options: {valid}")
    return chosen


def _selection_file() -> Path:
    return data / 'cli_selection.json'


def load_saved_cli_selection() -> list[str] | None:
    p = _selection_file()
    if not p.is_file():
        return None
    try:
        obj = json.loads(p.read_text(encoding='utf-8'))
        items = obj.get('clis') if isinstance(obj, dict) else None
        if isinstance(items, list):
            return [c for c in items if c in VENDOR_CLIS]
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return None


def save_cli_selection(selected: list[str]) -> None:
    try:
        data.mkdir(parents=True, exist_ok=True)
        _selection_file().write_text(
            json.dumps({'clis': list(selected)}, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
    except OSError:
        pass


def prompt_cli_selection(report: dict) -> list[str]:
    """Interactively prompt the user in a TTY to choose which vendor model CLIs to install."""
    saved = load_saved_cli_selection()
    installed_now = [k for k in VENDOR_CLI_ORDER if report['providers'].get(k)]
    if saved is not None:
        default_list = saved
    elif installed_now:
        default_list = installed_now
    else:
        default_list = list(VENDOR_CLI_ORDER)

    default_label = ','.join(default_list) if default_list else 'none'
    print('\n=== 选择需要安装/启用的模型厂商 CLI (Select Vendor Model CLIs) ===')
    for idx, key in enumerate(VENDOR_CLI_ORDER, start=1):
        meta = VENDOR_CLIS[key]
        path = report['provider_paths'].get(key)
        status = f'已安装 ({path})' if path else '未安装'
        print(f'  [{idx}] {key:<7} - {meta["label"]} [{status}]')
    print('  [all] 全部安装 (bl,openai,mmx,arkcli)    [none] 暂不安装厂商 CLI（仅装核心运行依赖）')

    while True:
        try:
            ans = input(f'请输入序号或名称（逗号分隔，直接回车默认 [{default_label}]）: ').strip()
        except EOFError:
            return default_list
        if not ans:
            save_cli_selection(default_list)
            return default_list
        try:
            chosen = parse_cli_selection(ans)
            save_cli_selection(chosen)
            return chosen
        except ValueError as exc:
            print(f'输入无效: {exc}')


def resolve_cli_selection(
    report: dict,
    *,
    clis: str | None = None,
    interactive: bool = True,
) -> list[str]:
    explicit = clis if clis is not None else os.environ.get('VIRAL_INSTALL_CLIS')
    if explicit is not None and explicit.strip() != '':
        chosen = parse_cli_selection(explicit)
        save_cli_selection(chosen)
        return chosen
    if interactive and sys.stdin.isatty() and sys.stdout.isatty():
        return prompt_cli_selection(report)
    saved = load_saved_cli_selection()
    if saved is not None:
        return saved
    print(
        'Non-interactive mode: skipping vendor CLI prompt '
        '(use --clis bl,openai,mmx,arkcli|all|none or VIRAL_INSTALL_CLIS to select vendor CLIs).'
    )
    return []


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

    provider_paths = {k: find_vendor_cli(k) for k in VENDOR_CLI_ORDER}
    openai_path = provider_paths['openai']
    openai_help = _probe(openai_path, 'images', '--help') if openai_path else ''
    openai_images_ok = bool(openai_path) and ('generate' in openai_help and 'edit' in openai_help)

    node_ok = bool(shutil.which('node')) and _probe('node', '-p', 'typeof WebSocket').strip() == 'function'
    api_keys = [k for k in API_KEY_ENVS if os.getenv(k)]

    return {
        'ok': all(required.values()),
        'required': required,
        'missing_required': [k for k, v in required.items() if not v],
        'provider_paths': provider_paths,
        'providers': {
            **{k: bool(provider_paths[k]) for k in VENDOR_CLI_ORDER},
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


def _needs_deps(report: dict, selected_clis: list[str]) -> list[str]:
    missing: list[str] = []
    req = report['required']
    if not req['ffmpeg'] or not req['ffprobe']:
        missing.append('ffmpeg')
    if not req['Pillow']:
        missing.append('Pillow')
    if not report['optional']['node'] and (
        shutil.which('brew')
        or any(VENDOR_CLIS[c]['method'] == 'npm' and not report['providers'][c] for c in selected_clis)
    ):
        missing.append('node')
    for cli_name in selected_clis:
        if not report['providers'].get(cli_name):
            missing.append(cli_name)
    return missing


def _try_optional_install(label: str, *cmd) -> bool:
    try:
        run(*cmd)
        return True
    except (OSError, sp.SubprocessError) as exc:
        print(f'WARNING: optional dependency install failed for {label}: {exc}', file=sys.stderr)
        return False


def deps(selected_clis: list[str] | None = None):
    _prepend_runtime_path()
    chosen_clis = list(selected_clis) if selected_clis is not None else []
    data.mkdir(parents=True, exist_ok=True)
    os.environ['HOMEBREW_NO_AUTO_UPDATE'] = '1'
    os.environ['HOMEBREW_NO_INSTALL_UPGRADE'] = '1'
    brew = shutil.which('brew')

    if brew:
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            print('Installing missing required dependency via Homebrew: ffmpeg')
            run(brew, 'install', 'ffmpeg')
        needs_npm = any(VENDOR_CLIS[c]['method'] == 'npm' and not find_vendor_cli(c) for c in chosen_clis)
        if not shutil.which('node') or (needs_npm and not shutil.which('npm')):
            print('Installing Node.js/npm via Homebrew: node')
            _try_optional_install('node', brew, 'install', 'node')

    for cli_name in chosen_clis:
        existing = find_vendor_cli(cli_name)
        if existing:
            print(f'Vendor CLI already available: {cli_name} ({existing})')
            continue
        meta = VENDOR_CLIS[cli_name]
        spec = os.environ.get(meta['spec_env'], meta['default_spec']) if meta['spec_env'] else meta['default_spec']
        if meta['method'] == 'brew_cask':
            if brew:
                print(f'Installing selected vendor CLI via Homebrew: {cli_name}')
                _try_optional_install(cli_name, brew, 'install', '--cask', spec)
            else:
                print(f'WARNING: Homebrew not found; install {cli_name} manually: {meta["hint"]}', file=sys.stderr)
        elif meta['method'] == 'npm':
            if shutil.which('npm'):
                print(f'Installing selected vendor CLI via npm: {cli_name} ({spec})')
                _try_optional_install(cli_name, 'npm', 'install', '--prefix', data, '-g', spec, *meta['extra_args'])
            else:
                print(f'WARNING: npm not found; install {cli_name} manually: {meta["hint"]}', file=sys.stderr)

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
                run(py, '-m', 'pip', 'install', '--retries', '2', '--timeout', '15', 'Pillow>=10,<13')
            except sp.CalledProcessError:
                if created_venv:
                    shutil.rmtree(data / 'venv', ignore_errors=True)
                raise
    _prepend_runtime_path()


def print_remediation(report: dict) -> None:
    missing = report['missing_required']
    prov = report['providers']
    any_prov = any(prov[k] for k in VENDOR_CLI_ORDER) or bool(prov['api_keys'])
    if not missing and any_prov:
        return
    print('\nDependency remediation hints:', file=sys.stderr)
    if sys.platform == 'darwin':
        if any(k in missing for k in ('ffmpeg', 'ffprobe', 'FFmpeg libass')):
            print('  - FFmpeg (with libass): brew install ffmpeg', file=sys.stderr)
        if 'git' in missing:
            print('  - Git: xcode-select --install  (or: brew install git)', file=sys.stderr)
        if 'curl' in missing:
            print('  - curl: brew install curl', file=sys.stderr)
    else:
        if any(k in missing for k in ('git', 'ffmpeg', 'ffprobe', 'FFmpeg libass', 'curl')):
            print('  - System tools (Debian/Ubuntu): sudo apt install -y git curl python3-venv ffmpeg fontconfig fonts-noto-cjk', file=sys.stderr)
    if 'FFmpeg libass' in missing:
        print('  - FFmpeg libass missing: switch to an FFmpeg build compiled with --enable-libass', file=sys.stderr)
    if 'Pillow' in missing:
        print('  - Pillow: ensure python3-venv is installed, then rerun ./install.sh deps', file=sys.stderr)
    if not any_prov:
        for k in VENDOR_CLI_ORDER:
            print(f'  - {k}: {VENDOR_CLIS[k]["hint"]}', file=sys.stderr)


def doctor(*, require_curl: bool = False) -> bool:
    report = inspect_env(require_curl=require_curl)
    for label, passed in report['required'].items():
        print('OK' if passed else 'MISSING', label)

    prov = report['providers']
    for cli_name in VENDOR_CLI_ORDER:
        if cli_name == 'openai' and prov['openai']:
            if prov['openai_images']:
                print('Optional: openai available (images generate/edit verified)')
            else:
                print('WARNING: openai found in PATH, but `openai images generate/edit` check failed (ensure official OpenAI CLI is installed)')
        else:
            print(f'Optional: {cli_name}', 'available' if prov[cli_name] else 'not installed')

    if not any(prov[k] for k in VENDOR_CLI_ORDER) and not prov['api_keys']:
        print('WARNING: No vendor model CLI (bl / openai / mmx / arkcli) or provider API key detected; install at least one before video production.')

    opt = report['optional']
    if not opt['node22'] or not opt['chrome']:
        print('Optional: Node 22+ / Chrome missing; Y2K uses simplified fallback')
    print('Check only the selected provider credentials separately.')
    if not report['ok']:
        print_remediation(report)
    return report['ok']


def ensure_dependencies(
    *,
    auto_install: bool = True,
    require_curl: bool = False,
    clis: str | None = None,
    interactive: bool = True,
) -> bool:
    """Check required tools and user-selected vendor CLIs before install; install missing items first."""
    report = inspect_env(require_curl=require_curl)
    selected_clis: list[str] = []
    if auto_install:
        selected_clis = resolve_cli_selection(report, clis=clis, interactive=interactive)
    missing = _needs_deps(report, selected_clis)
    if auto_install and missing:
        print('Preflight detected missing dependencies/CLIs:', ', '.join(missing))
        print('Installing missing dependencies before skill/plugin installation...')
        deps(selected_clis=selected_clis)
    elif auto_install and selected_clis:
        # Still confirm already-available selected CLIs for clarity
        for c in selected_clis:
            path = report['provider_paths'].get(c)
            if path:
                print(f'Selected vendor CLI ready: {c} ({path})')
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
    parser.add_argument(
        '--clis',
        '--providers',
        dest='clis',
        default=None,
        help='Comma-separated vendor CLIs to install: bl,openai,mmx,arkcli,all,none (prompts interactively in TTY when omitted)',
    )
    parser.add_argument(
        '--non-interactive',
        '-y',
        action='store_true',
        help='Do not prompt interactively for vendor CLI selection',
    )
    args = parser.parse_args()

    if args.with_deps and args.skip_deps:
        parser.error('Cannot combine --with-deps and --skip-deps')
    if args.clis is not None:
        try:
            parse_cli_selection(args.clis)
        except ValueError as exc:
            parser.error(str(exc))

    # v1 ran manage.py install directly after pulling, even for upgrade --with-deps.
    # An old launcher cannot convey intent, so never mutate dependencies in that case.
    if args.action == 'install' and not os.getenv('VIRAL_ACTION'):
        print('Legacy launcher: skill-only migration. Use ./install.sh for new installations.')
        args.action = 'upgrade'
        os.environ['VIRAL_ACTION'] = 'apply'

    if args.action == 'upgrade' and os.environ.get('VIRAL_ACTION') != 'apply':
        if args.with_deps or args.skip_deps or args.clis is not None:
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
        if not ensure_dependencies(auto_install=True, clis=args.clis, interactive=not args.non_interactive):
            sys.exit('Preflight failed. Required dependencies are still missing.')
        return

    if args.action == 'install':
        if not args.skip_deps:
            if not ensure_dependencies(auto_install=True, clis=args.clis, interactive=not args.non_interactive):
                sys.exit('Preflight failed. No agent skill files written.')
        else:
            doctor()

    if args.action in ('install', 'upgrade'):
        for a in agents:
            install(a, replace_unmanaged=args.replace)


if __name__ == '__main__':
    main()
