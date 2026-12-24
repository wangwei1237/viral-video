"""Offline assertions. No real user settings, schedulers or plugin managers."""
from pathlib import Path
from unittest.mock import patch
import hashlib, json, os, plistlib, sys, tempfile, zipfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
from native import CLIENTS, ID, MARKET, schedule, sync
for path in ['.agents/plugins','.claude-plugin','.antigravity-plugin']:
    m=json.loads((root/path/'marketplace.json').read_text())
    assert m['name']==MARKET and [p['name'] for p in m['plugins']]==['viral-video']
entry=m['plugins'][0]
archive=root/'dist'/('viral-video-'+entry['version']+'.zip')
assert hashlib.sha256(archive.read_bytes()).hexdigest()==entry['source']['sha256']
plugin=root/'plugins/viral-video'
for agent in CLIENTS:
    assert json.loads((plugin/f'.{agent}-plugin/plugin.json').read_text())['version']==entry['version']
with zipfile.ZipFile(archive) as z:
    for n in z.namelist(): assert z.read(n)==(plugin/n).read_bytes()
    assert 'skills/viral-video/SKILL.md' in z.namelist()
with patch('native.catalog',return_value=True), patch('native.installed',return_value=None), patch('native.run') as run:
    for agent in CLIENTS: sync(agent,'upgrade')
    run.assert_not_called()
with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,HOME=d),patch('sys.platform','darwin'),patch('native.run'),patch('native.sp.run'):
    schedule('codex','auto-on')
    f=next(Path(d).rglob('*.plist'))
    spec=plistlib.loads(f.read_bytes())
    assert spec['ProgramArguments'][-3:]==['upgrade','--agent','codex']
    assert spec['StartInterval']==86400
    schedule('codex','auto-off')
    assert not f.exists()
print('Marketplace checks passed')
