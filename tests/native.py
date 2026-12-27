"""Offline assertions. No real user settings, schedulers or plugin managers."""
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import plistlib
import subprocess as sp
import sys
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tools'))
import native
from native import CLIENTS, ID, MARKET, agy_install_local, catalog, installed, restore_executables, schedule, sync
from distribution import EXECUTABLES

# 1. Verify all 4 marketplace catalogs (Codex, Claude, Cursor, Antigravity)
for path in ['.agents/plugins', '.claude-plugin', '.cursor-plugin', '.antigravity-plugin']:
    m = json.loads((root / path / 'marketplace.json').read_text(encoding='utf-8'))
    assert m['name'] == MARKET and [p['name'] for p in m['plugins']] == ['viral-video'], path

entry = m['plugins'][0]
archive = root / 'dist' / ('viral-video-' + entry['version'] + '.zip')
assert archive.is_file(), archive
assert hashlib.sha256(archive.read_bytes()).hexdigest() == entry['source']['sha256']

# 2. Verify all 4 plugin manifests share identical version and name
plugin = root / 'plugins/viral-video'
for agent in (*CLIENTS, 'cursor'):
    meta = json.loads((plugin / f'.{agent}-plugin/plugin.json').read_text(encoding='utf-8'))
    assert meta['version'] == entry['version'] and meta['name'] == 'viral-video', agent

# 3. Verify Antigravity archive integrity, logo asset, NOTICE.md, and executable restoration
with zipfile.ZipFile(archive) as z:
    names = set(z.namelist())
    for n in names:
        assert not set(Path(n).parts) & {'projects', 'logs', '__pycache__', '.env'}
        assert not n.endswith(('.db', '.log', '.pyc', '.sqlite', '.pem'))
        assert z.read(n) == (plugin / n).read_bytes(), f'Archive out of sync: {n}'
    assert 'skills/viral-video/SKILL.md' in names
    assert 'skills/viral-video/NOTICE.md' in names
    assert 'assets/logo.svg' in names
    assert 'skills/viral-video/scripts/spark' not in names

with tempfile.TemporaryDirectory() as d:
    unpacked = Path(d) / 'plugin'
    with zipfile.ZipFile(archive) as z:
        z.extractall(unpacked)
    restore_executables(unpacked)
    for rel in EXECUTABLES:
        assert os.access(unpacked / 'skills/viral-video' / rel, os.X_OK), rel
    ws = Path(d) / 'ws'
    ws.mkdir()
    check = sp.run(
        [unpacked / 'skills/viral-video/scripts/viral', 'probe', 'check'],
        cwd=ws,
        env=dict(
            PATH=os.environ['PATH'],
            HOME=str(ws),
            PYTHONPATH=str(Path(__import__('PIL').__file__).parents[1]),
        ),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert check.returncode == 0 and json.loads(check.stdout)['version'] == entry['version'], (check.stdout, check.stderr)

# 4. Schema-resilient Claude & Codex JSON parsing
claude_market_variants = [
    [{'name': MARKET, 'url': 'https://github.com/wangwei1237/viral-video.git'}],
    [{'name': MARKET, 'source': {'type': 'git', 'url': 'https://github.com/wangwei1237/viral-video'}}],
    [{'name': MARKET, 'source': {'type': 'github', 'repo': 'wangwei1237/viral-video'}}],
]
for variant in claude_market_variants:
    with patch('native.query', return_value=variant):
        assert catalog('claude') is True

with patch('native.query', return_value=[{'name': MARKET, 'source': {'type': 'git', 'url': 'https://example.com/other.git'}}]):
    try:
        catalog('claude')
        raise AssertionError('Expected foreign marketplace origin to raise ValueError')
    except ValueError:
        pass

claude_list_variants = [
    [{'id': ID, 'scope': 'user', 'version': entry['version'], 'enabled': True}],
    [{'name': 'viral-video', 'marketplace': MARKET, 'scope': 'user', 'version': entry['version'], 'enabled': True}],
    {'installed': [{'name': 'viral-video', 'marketplace': MARKET, 'version': entry['version']}]},
]
for variant in claude_list_variants:
    with patch('native.query', return_value=variant):
        row = installed('claude')
        assert row and row['version'] == entry['version']

codex_list_variants = [
    {'installed': [{'pluginId': ID, 'version': entry['version'], 'enabled': True}]},
    [{'id': ID, 'version': entry['version'], 'enabled': True}],
    {'plugins': [{'name': 'viral-video', 'marketplace': MARKET, 'version': entry['version']}]},
]
for variant in codex_list_variants:
    with patch('native.query', return_value=variant):
        row = installed('codex')
        assert row and row['version'] == entry['version']

# 5. Upgrade never touches uninstalled/disabled plugins and never invokes preflight deps
with patch('native.catalog', return_value=True), patch('native.installed', return_value=None), patch('native.run') as run_mock:
    for agent in CLIENTS:
        sync(agent, 'upgrade')
    run_mock.assert_not_called()

# 6. Install runs preflight_dependencies before sync (and forwards --clis / --non-interactive); upgrade does NOT
with patch('sys.argv', ['native.py', 'install', '--agent', 'claude']), \
     patch('native.shutil.which', return_value='/usr/bin/claude'), \
     patch('native.preflight_dependencies') as preflight_mock, \
     patch('native.sync') as sync_mock:
    native.main()
    preflight_mock.assert_called_once_with(require_curl=False, clis=None, interactive=True)
    sync_mock.assert_called_once_with('claude', 'install', local=False)

with patch('sys.argv', ['native.py', 'install', '--agent', 'antigravity', '--clis', 'mmx,arkcli', '--non-interactive']), \
     patch('native.shutil.which', return_value='/usr/bin/agy'), \
     patch('native.preflight_dependencies') as preflight_mock, \
     patch('native.sync') as sync_mock:
    native.main()
    preflight_mock.assert_called_once_with(require_curl=True, clis='mmx,arkcli', interactive=False)
    sync_mock.assert_called_once_with('antigravity', 'install', local=False)

with patch('sys.argv', ['native.py', 'install', '--agent', 'antigravity', '--local', '--skip-deps']), \
     patch('native.shutil.which', return_value='/usr/bin/agy'), \
     patch('native.preflight_dependencies') as preflight_mock, \
     patch('native.sync') as sync_mock:
    native.main()
    preflight_mock.assert_not_called()
    sync_mock.assert_called_once_with('antigravity', 'install', local=True)

with patch('sys.argv', ['native.py', 'upgrade', '--agent', 'claude']), \
     patch('native.shutil.which', return_value='/usr/bin/claude'), \
     patch('native.preflight_dependencies') as preflight_mock, \
     patch('native.sync') as sync_mock:
    native.main()
    preflight_mock.assert_not_called()
    sync_mock.assert_called_once_with('claude', 'upgrade', local=False)

# 7. Antigravity local install validates and installs from local plugin directory
with patch('native.run') as run_mock, patch('native.installed', return_value={'name': 'viral-video', 'version': entry['version']}):
    agy_install_local()
    assert run_mock.call_count == 2
    assert run_mock.call_args_list[0].args == ('agy', 'plugin', 'validate', str(plugin), '--strict')
    assert run_mock.call_args_list[1].args == ('agy', 'plugin', 'install', str(plugin))

# 8. macOS LaunchAgent daily updater schedule
with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, HOME=d), patch('sys.platform', 'darwin'), patch('native.run'), patch('native.sp.run'):
    schedule('codex', 'auto-on')
    assert (Path(d) / '.local/share/viral-video-updater/codex/distribution.py').is_file()
    f = next(Path(d).rglob('*.plist'))
    spec = plistlib.loads(f.read_bytes())
    assert spec['ProgramArguments'][-3:] == ['upgrade', '--agent', 'codex']
    assert spec['StartInterval'] == 86400
    schedule('codex', 'auto-off')
    assert not f.exists()

# 9. Vendor CLI selection parser & interactive TTY prompt in manage.py
import manage
assert manage.parse_cli_selection('all') == ['bl', 'openai', 'mmx', 'arkcli']
assert manage.parse_cli_selection('none') == []
assert manage.parse_cli_selection('1, 3, 4') == ['bl', 'mmx', 'arkcli']
assert manage.parse_cli_selection('minimax,volc') == ['mmx', 'arkcli']
try:
    manage.parse_cli_selection('unknown_cli')
    raise AssertionError('Expected ValueError for unknown vendor CLI')
except ValueError:
    pass

dummy_report = {
    'providers': {'bl': False, 'openai': True, 'mmx': False, 'arkcli': False},
    'provider_paths': {'bl': None, 'openai': '/opt/homebrew/bin/openai', 'mmx': None, 'arkcli': None},
}
with tempfile.TemporaryDirectory() as td, patch.object(manage, 'data', Path(td)):
    with patch('builtins.input', side_effect=['bad-choice', '3,4']):
        picked = manage.prompt_cli_selection(dummy_report)
        assert picked == ['mmx', 'arkcli']
        assert manage.load_saved_cli_selection() == ['mmx', 'arkcli']
    with patch('builtins.input', return_value=''):
        assert manage.prompt_cli_selection(dummy_report) == ['mmx', 'arkcli']

print('Marketplace checks passed')
