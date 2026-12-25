"""Offline assertions. No real user settings, schedulers or plugin managers."""
from pathlib import Path
from unittest.mock import patch
import hashlib, json, os, plistlib, sys, tempfile, zipfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
from native import CLIENTS, ID, MARKET, restore_executables, schedule, sync
from distribution import EXECUTABLES
import subprocess as sp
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
    for n in z.namelist():
        assert not set(Path(n).parts)&{'projects','logs','__pycache__','.env'}
        assert not n.endswith(('.db','.log','.pyc','.sqlite','.pem'))
        assert z.read(n)==(plugin/n).read_bytes()
    assert 'skills/viral-video/SKILL.md' in z.namelist()
    assert 'skills/viral-video/scripts/spark' not in z.namelist()
with tempfile.TemporaryDirectory() as d:
    unpacked=Path(d)/'plugin'
    with zipfile.ZipFile(archive) as z: z.extractall(unpacked)
    restore_executables(unpacked)
    for rel in EXECUTABLES:
        assert os.access(unpacked/'skills/viral-video'/rel,os.X_OK),rel
    ws=Path(d)/'ws'
    ws.mkdir()
    check=sp.run([unpacked/'skills/viral-video/scripts/viral','probe','check'],cwd=ws,
                 env=dict(PATH=os.environ['PATH'],HOME=str(ws),
                          PYTHONPATH=str(Path(__import__('PIL').__file__).parents[1])),
                 capture_output=True,text=True,timeout=30)
    assert check.returncode==0 and json.loads(check.stdout)['version']==entry['version'],(check.stdout,check.stderr)
with patch('native.catalog',return_value=True), patch('native.installed',return_value=None), patch('native.run') as run:
    for agent in CLIENTS: sync(agent,'upgrade')
    run.assert_not_called()
with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,HOME=d),patch('sys.platform','darwin'),patch('native.run'),patch('native.sp.run'):
    schedule('codex','auto-on')
    assert (Path(d)/'.local/share/viral-video-updater/codex/distribution.py').is_file()
    f=next(Path(d).rglob('*.plist'))
    spec=plistlib.loads(f.read_bytes())
    assert spec['ProgramArguments'][-3:]==['upgrade','--agent','codex']
    assert spec['StartInterval']==86400
    schedule('codex','auto-off')
    assert not f.exists()
print('Marketplace checks passed')
