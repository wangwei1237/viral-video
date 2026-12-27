"""Manage native plugins for Antigravity, Claude Code, and Codex.

Install runs preflight dependency & CLI checks first (installing missing deps
before installing the plugin, unless --skip-deps is given). Upgrade and
scheduled auto-updates remain strictly plugin-only and never invoke package
managers.
"""
import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess as sp
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = 'https://github.com/wangwei1237/viral-video.git'
RAW = 'https://raw.githubusercontent.com/wangwei1237/viral-video/main/'
NAME = 'viral-video'
MARKET = NAME + '-market'
ID = NAME + '@' + MARKET
CLIENTS = {'antigravity': 'agy', 'claude': 'claude', 'codex': 'codex'}
ALLOWED_ORIGINS = frozenset({'https://github.com/wangwei1237/viral-video', 'wangwei1237/viral-video'})


def run(*args, capture=False):
    return sp.run(
        args,
        check=True,
        timeout=240,
        stdin=sp.DEVNULL,
        text=True,
        stdout=sp.PIPE if capture else None,
    ).stdout


def query(*args):
    out = run(*args, '--json', capture=True)
    return json.loads(out) if out and out.strip() else []


def _normalize_origin(raw) -> str:
    if not isinstance(raw, str):
        return ''
    s = raw.strip().rstrip('/')
    if s.endswith('.git'):
        s = s[:-4]
    return s


def _extract_origin(row: dict) -> str:
    candidates = [row.get('url'), row.get('repo')]
    src = row.get('source')
    if isinstance(src, dict):
        candidates.extend([src.get('url'), src.get('repo'), src.get('path'), src.get('source')])
    elif isinstance(src, str):
        candidates.append(src)
    msrc = row.get('marketplaceSource')
    if isinstance(msrc, dict):
        candidates.extend([msrc.get('url'), msrc.get('source'), msrc.get('repo')])
    elif isinstance(msrc, str):
        candidates.append(msrc)
    for c in candidates:
        norm = _normalize_origin(c)
        if norm:
            return norm
    return ''


def _extract_rows(payload, *keys) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for k in keys:
            val = payload.get(k)
            if isinstance(val, list):
                return val
    return []


def catalog(agent, *, local: bool = False):
    if agent == 'claude':
        rows = _extract_rows(query('claude', 'plugin', 'marketplace', 'list'), 'marketplaces')
    else:
        rows = _extract_rows(query('codex', 'plugin', 'marketplace', 'list'), 'marketplaces')
    allowed = set(ALLOWED_ORIGINS)
    if local:
        allowed.add(str(ROOT.resolve()))
    for row in rows:
        if not isinstance(row, dict) or row.get('name') != MARKET:
            continue
        origin = _extract_origin(row)
        if origin not in allowed:
            raise ValueError(f'{MARKET} already points to another source: {origin or "<unknown>"}')
        return True
    return False


def installed(agent):
    if agent == 'antigravity':
        rows = _extract_rows(query('agy', 'plugin', 'list'), 'plugins', 'installed')
        return next((r for r in rows if isinstance(r, dict) and r.get('name') == NAME), None)
    if agent == 'claude':
        rows = _extract_rows(query('claude', 'plugin', 'list'), 'installed', 'plugins')
        return next(
            (
                r for r in rows
                if isinstance(r, dict)
                and (r.get('id') == ID or (r.get('name') == NAME and r.get('marketplace') == MARKET))
                and r.get('scope', 'user') == 'user'
            ),
            None,
        )
    rows = _extract_rows(query('codex', 'plugin', 'list', '-m', MARKET), 'installed', 'plugins')
    return next(
        (
            r for r in rows
            if isinstance(r, dict)
            and (
                r.get('pluginId') == ID
                or r.get('id') == ID
                or (r.get('name') == NAME and r.get('marketplace', MARKET) == MARKET)
            )
        ),
        None,
    )


def restore_executables(plugin):
    from distribution import EXECUTABLES
    for name in EXECUTABLES:
        (plugin / 'skills/viral-video' / name).chmod(0o755)


def agy_install_local():
    plugin = ROOT / 'plugins/viral-video'
    if not (plugin / '.antigravity-plugin/plugin.json').is_file():
        raise ValueError(f'Local plugin directory not found: {plugin}')
    meta = json.loads((plugin / '.antigravity-plugin/plugin.json').read_text(encoding='utf-8'))
    if meta.get('name') != NAME:
        raise ValueError('Unexpected local plugin manifest')
    restore_executables(plugin)
    run('agy', 'plugin', 'validate', str(plugin), '--strict')
    run('agy', 'plugin', 'install', str(plugin))
    if (installed('antigravity') or {}).get('version') != meta['version']:
        raise ValueError('Antigravity version mismatch')


def agy_install(current, *, local: bool = False):
    if local:
        agy_install_local()
        return
    for tool in ('git', 'curl'):
        if not shutil.which(tool):
            raise ValueError(f'Missing required tool for Antigravity remote install: {tool}')
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        revision = run('git', 'ls-remote', '--exit-code', URL, 'refs/heads/main', capture=True).split()[0]
        pinned = RAW.removesuffix('main/') + revision + '/'

        def get(name):
            return sp.check_output(['curl', '-fsSL', '--max-time', '60', pinned + name])

        entry = json.loads(get('.antigravity-plugin/marketplace.json'))['plugins'][0]
        path = 'dist/viral-video-' + entry['version'] + '.zip'
        if entry['name'] != NAME or entry['source']['url'] != RAW + path:
            raise ValueError('Unexpected catalog entry')
        if current and current.get('version') == entry['version']:
            return
        data = get(path)
        if hashlib.sha256(data).hexdigest() != entry['source']['sha256']:
            raise ValueError('Archive digest mismatch')
        archive = tmp / 'plugin.zip'
        archive.write_bytes(data)
        plugin = tmp / NAME
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                if '..' in Path(item.filename).parts or not item.filename.startswith(
                    ('skills/viral-video/', '.antigravity-plugin/', 'assets/')
                ):
                    raise ValueError(item.filename)
            z.extractall(plugin)
        meta = json.loads((plugin / '.antigravity-plugin/plugin.json').read_text(encoding='utf-8'))
        if meta['name'] != NAME or meta['version'] != entry['version']:
            raise ValueError('Invalid archive')
        restore_executables(plugin)
        run('agy', 'plugin', 'validate', str(plugin), '--strict')
        run('agy', 'plugin', 'install', str(plugin))
        if (installed('antigravity') or {}).get('version') != entry['version']:
            raise ValueError('Antigravity version mismatch')


def sync(agent, action, *, local: bool = False):
    if agent != 'antigravity' and not catalog(agent, local=local):
        if action != 'install':
            print(agent, 'marketplace absent, skipping')
            return
        source = str(ROOT.resolve()) if local else URL
        run(agent, 'plugin', 'marketplace', 'add', source)
    current = installed(agent)
    if action == 'status':
        print(agent, current and current.get('version') or 'not installed')
        return
    if action == 'upgrade' and (not current or not current.get('enabled', True)):
        print(agent, 'not installed or disabled, skipping')
        return
    if agent == 'antigravity':
        agy_install(current, local=local)
    elif agent == 'claude':
        run('claude', 'plugin', 'marketplace', 'update', MARKET)
        run('claude', 'plugin', 'update' if current else 'install', ID)
    else:
        run('codex', 'plugin', 'marketplace', 'upgrade', MARKET)
        run('codex', 'plugin', 'add', ID)
    row = installed(agent)
    if not row:
        raise ValueError('Installation not found: ' + agent)
    print(agent, NAME, row.get('version'))


def preflight_dependencies(
    *,
    require_curl: bool = False,
    clis: str | None = None,
    interactive: bool = True,
) -> None:
    """Run shared pre-install dependency check and install missing items before native plugin install."""
    tools_dir = str(Path(__file__).resolve().parent)
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import manage
    if not manage.ensure_dependencies(
        auto_install=True,
        require_curl=require_curl,
        clis=clis,
        interactive=interactive,
    ):
        sys.exit('Preflight failed. Required dependencies are missing; no native plugin installed.')


def schedule(agent, action):
    if sys.platform != 'darwin':
        sys.exit('macOS LaunchAgent only. On Linux schedule marketplace.sh upgrade with cron.')
    label = 'io.github.wangwei1237.viral-video.' + agent
    file = Path.home() / 'Library/LaunchAgents' / (label + '.plist')
    domain = 'gui/' + str(os.getuid())
    dest = Path.home() / '.local/share/viral-video-updater' / agent
    if action == 'auto-off':
        if file.exists():
            if sp.run(['launchctl', 'print', domain + '/' + label], stdout=sp.DEVNULL).returncode == 0:
                run('launchctl', 'bootout', domain + '/' + label)
            file.unlink()
        return
    if file.exists():
        sys.exit('Already configured. Use auto-off before changing.')
    dest.mkdir(parents=True, exist_ok=True)
    file.parent.mkdir(parents=True, exist_ok=True)
    # Schedule a fixed copy; refreshing the skill never replaces updater code.
    shutil.copyfile(__file__, dest / 'native.py')
    shutil.copyfile(Path(__file__).with_name('distribution.py'), dest / 'distribution.py')
    env = {
        'PATH': ':'.join(p for p in os.environ['PATH'].split(':') if p.startswith('/')),
        'GIT_TERMINAL_PROMPT': '0',
    }
    spec = dict(
        Label=label,
        ProgramArguments=[sys.executable, '-B', str(dest / 'native.py'), 'upgrade', '--agent', agent],
        StartInterval=86400,
        EnvironmentVariables=env,
        StandardOutPath=str(dest / 'out.log'),
        StandardErrorPath=str(dest / 'error.log'),
    )
    file.write_bytes(plistlib.dumps(spec))
    try:
        run('launchctl', 'bootstrap', domain, str(file))
    except Exception:
        file.unlink()
        raise
    print('Daily update:', file)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['install', 'upgrade', 'status', 'auto-on', 'auto-off'])
    parser.add_argument('--agent', choices=[*CLIENTS, 'all'], default='all')
    parser.add_argument('--skip-deps', action='store_true', help='Skip pre-install dependency check and auto-install (install only)')
    parser.add_argument('--local', action='store_true', help='Install/upgrade from this local repository checkout instead of GitHub')
    parser.add_argument(
        '--clis',
        '--providers',
        dest='clis',
        default=None,
        help='Comma-separated vendor CLIs to install during preflight: bl,openai,mmx,arkcli,all,none',
    )
    parser.add_argument(
        '--non-interactive',
        '-y',
        action='store_true',
        help='Do not prompt interactively for vendor CLI selection during install',
    )
    args = parser.parse_args()

    if args.skip_deps and args.action != 'install':
        parser.error('--skip-deps is only valid with install')
    if (args.clis is not None or args.non_interactive) and args.action != 'install':
        parser.error('--clis and --non-interactive are only valid with install')
    if args.local and args.action not in ('install', 'upgrade'):
        parser.error('--local is only valid with install or upgrade')

    if args.action.startswith('auto-'):
        schedule(args.agent, args.action)
        return

    targets_to_run = []
    for a, cli in CLIENTS.items():
        if args.agent not in (a, 'all'):
            continue
        if not shutil.which(cli):
            if args.agent != 'all':
                sys.exit('Missing ' + cli)
            continue
        targets_to_run.append(a)
    if not targets_to_run:
        sys.exit('No supported client CLI found')

    if args.action == 'install' and not args.skip_deps:
        need_curl = ('antigravity' in targets_to_run) and not args.local
        preflight_dependencies(
            require_curl=need_curl,
            clis=args.clis,
            interactive=not args.non_interactive,
        )

    failed = []
    for a in targets_to_run:
        try:
            sync(a, args.action, local=args.local)
        except (ValueError, OSError, sp.SubprocessError, KeyError, zipfile.BadZipFile) as e:
            print(a, e, file=sys.stderr)
            failed.append(a)
    if failed:
        sys.exit('Failed: ' + ', '.join(failed))


if __name__ == '__main__':
    main()
