"""Automated architecture boundaries and v2.2->v3.0 review regression suite."""
import ast, hashlib, json, os, re, shutil, sqlite3, stat, subprocess as sp, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = Path(os.getenv('TEST_VIRAL_DIR', ROOT / 'plugins/viral-video/skills/viral-video'))
PKG = V / 'viral_video'
sys.path.insert(0, str(V))
sys.path.insert(0, str(ROOT / 'tools'))


def check_static_architecture():
    # 1. Single public CLI entry under scripts/, no legacy spark/lib/old scripts
    scripts = sorted(p.name for p in (V / 'scripts').iterdir() if not p.name.startswith('.'))
    assert scripts == ['viral'], f'Expected only scripts/viral, found {scripts}'
    assert not (V / 'lib').exists(), 'Legacy lib/ directory must be removed'
    assert not (V / 'scripts/spark').exists(), 'Legacy scripts/spark must be removed'

    # 2. Zero SPARK_VIDEO_* / VIDEOGEN_* outside migrations
    legacy_re = re.compile(r'\b(?:SPARK_VIDEO|VIDEOGEN)_[A-Z0-9_]+')
    for p in list(PKG.rglob('*.py')) + [V / 'scripts/viral', PKG / 'adapters/bailian']:
        if not p.is_file():
            continue
        if 'migrations' in p.parts:
            continue
        hits = legacy_re.findall(p.read_text())
        assert not hits, f'Legacy env var in {p.relative_to(V)}: {hits}'

    # 2b. Single config directory source of truth (only core/settings.py may hardcode .config/viral-video)
    for p in PKG.rglob('*.py'):
        if p == PKG / 'core/settings.py':
            continue
        assert '.config/viral-video' not in p.read_text(), f'Hardcoded .config/viral-video outside core/settings.py: {p.relative_to(V)}'

    # 3. Dependency direction and acyclic import graph across viral_video
    edges = {}
    for p in sorted(PKG.rglob('*.py')):
        mod = 'viral_video.' + '.'.join(p.relative_to(PKG).with_suffix('').parts)
        if mod.endswith('.__init__'):
            mod = mod[:-9]
        tree = ast.parse(p.read_text())
        imps = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith('viral_video'):
                for alias in node.names:
                    candidate = node.module + '.' + alias.name
                    if (PKG / Path(*candidate.split('.')[1:])).with_suffix('.py').is_file():
                        imps.add(candidate)
                    else:
                        imps.add(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith('viral_video'):
                        imps.add(alias.name)
        imps.discard(mod)
        edges[mod] = sorted(imps)

    # Domain must stay pure (no cli/application/adapters/storage/presentation/quality)
    forbidden_for_domain = ('viral_video.cli', 'viral_video.application', 'viral_video.adapters',
                            'viral_video.storage', 'viral_video.presentation', 'viral_video.quality')
    for mod, imps in edges.items():
        if mod.startswith('viral_video.domain.'):
            bad = [i for i in imps if i.startswith(forbidden_for_domain)]
            assert not bad, f'Domain layer {mod} must not depend on {bad}'
        if mod.startswith('viral_video.ports.'):
            bad = [i for i in imps if i.startswith(('viral_video.adapters', 'viral_video.application', 'viral_video.cli'))]
            assert not bad, f'Ports layer {mod} must not depend on {bad}'

    # Cycle detection (DFS 3-color)
    color = {}
    def dfs(node, trail):
        color[node] = 1
        for nxt in edges.get(node, []):
            if nxt not in edges:
                continue
            if color.get(nxt) == 1:
                raise AssertionError(f'Circular import detected: {" -> ".join(trail + [nxt])}')
            if color.get(nxt, 0) == 0:
                dfs(nxt, trail + [nxt])
        color[node] = 2

    for mod in edges:
        if color.get(mod, 0) == 0:
            dfs(mod, [mod])

    # 4. Mode packs and style packs present
    expected_modes = {'drama', 'cinematic', 'commercial', 'documentary', 'educational', 'atmospheric'}
    actual_modes = {p.name for p in (V / 'modes').iterdir() if p.is_dir()}
    assert actual_modes == expected_modes, f'Missing mode packs: {expected_modes - actual_modes}'
    for mode in expected_modes:
        for fname in ('MODE.md', 'workflow.json', 'quality.json'):
            assert (V / 'modes' / mode / fname).is_file(), f'Missing modes/{mode}/{fname}'
    for fname in ('STYLE.md', 'style.json', 'quality.json'):
        assert (V / 'styles/y2k-tv-commercial' / fname).is_file(), f'Missing y2k style file {fname}'

    # 5. Documentation consistency (no dead Spark execution instructions)
    dead_doc_re = re.compile(r'SPARK_VIDEO_|VIDEOGEN_|scripts/spark|spark <P>|uv run scripts/|render_shot\.py|render_all\.py|gate\.py|scripts/env\.sh')
    doc_files = [V / 'SKILL.md', V / 'references/operations.md', V / 'references/providers.md',
                 V / 'references/quality.md', V / 'references/media_sourcing.md', V / 'references/studio/manual.md']
    doc_files.extend((V / 'references/studio').glob('*/guide.md'))
    for doc in doc_files:
        hits = dead_doc_re.findall(doc.read_text())
        assert not hits, f'Legacy execution instruction left in {doc.relative_to(V)}: {hits}'
    assert (V / 'NOTICE.md').is_file() and 'JohnKeating1997/spark-video' in (V / 'NOTICE.md').read_text()


def check_runtime_regressions():
    from viral_video.storage import ledger
    from viral_video.application import compiler

    with tempfile.TemporaryDirectory() as t:
        root = Path(t).resolve()
        ep = root / 'projects/test/episode-001'
        ep.mkdir(parents=True)
        plan = ep.parent / 'creative_plan.json'
        base_plan = dict(
            duration=6, primary='drama', secondary=[], dialogue=False, narration=False,
            subtitles=True, production_mode='drama', subtitle_options=dict(color='#FFFFFF'),
            allow_empty_assets=True, allow_empty_assets_reason='architecture regression fixture',
        )
        plan.write_text(json.dumps(base_plan))
        env = dict(
            PATH=os.environ['PATH'], HOME=str(root),
            UV_CACHE_DIR=os.environ.get('UV_CACHE_DIR', str(Path.home() / '.cache/uv')),
            UV_OFFLINE='1', VIRAL_PROJECTS_DIR=str(root / 'projects'),
            PYTHONPATH=str(Path(__import__('PIL').__file__).parents[1]),
        )

        def cli(*args, fail=False, extra_env=None):
            run_env = dict(env, **(extra_env or {}))
            p = sp.run([V / 'scripts/viral', 'test', *args], cwd=root, env=run_env, capture_output=True, text=True, timeout=60)
            assert bool(p.returncode) == fail, (args, p.stdout[-400:], p.stderr[-600:])
            return p.stdout

        def approve(stage, file_path):
            ticket = json.loads(cli('finish', stage, file_path))
            assert ticket['status'] == 'PENDING', ticket
            res = root / f'res-{stage}.json'
            res.write_text(json.dumps(dict(
                id=ticket['id'], verdict='PASS',
                evidence={k: f'Verified concrete {stage} criterion {k}' for k in ticket['criteria']},
                responses=[f'Addressed warning for {stage}: {w}' for w in ticket['warnings']],
            )))
            out = json.loads(cli('assess', stage, res))
            assert out['status'] == 'PASS', out
            return out

        # R1. Unified gate rejects 1-byte fake MP4
        (ep / 'final').mkdir()
        (ep / 'final/empty.mp4').write_text('x')
        (ep / 'viewer.html').write_text('x')
        gate_out = json.loads(cli('gate', 'check', 'final', fail=True))
        assert gate_out['passed'] is False

        # R2. Reject placeholder evidence ('xxxxx' & identical across criteria)
        ticket = json.loads(cli('finish', 'creative', plan))
        assert ticket['status'] == 'PENDING'
        bad_ev = root / 'bad-ev.json'
        bad_ev.write_text(json.dumps(dict(id=ticket['id'], verdict='PASS',
                                          evidence={k: 'xxxxx' for k in ticket['criteria']})))
        cli('assess', 'creative', bad_ev, fail=True)
        dup_ev = root / 'dup-ev.json'
        dup_ev.write_text(json.dumps(dict(id=ticket['id'], verdict='PASS',
                                          evidence={k: 'Same repeated sentence across keys' for k in ticket['criteria']})))
        cli('assess', 'creative', dup_ev, fail=True)
        approve('creative', plan)

        # R3. Reject 1-byte placeholder text and cross-stage reused file
        tiny = root / 'tiny.txt'
        tiny.write_text('x')
        tiny_ticket = json.loads(cli('finish', 'script', tiny))
        assert tiny_ticket['status'] == 'REWORK' and any('Placeholder' in i for i in tiny_ticket['issues'])

        script_file = ep / 'script.md'
        script_file.write_text('Scene 1: Protagonist enters the station and spots the envelope.')
        approve('script', script_file)

        # Reusing script.md for character must fail
        reuse_ticket = json.loads(cli('finish', 'character', script_file))
        assert reuse_ticket['status'] == 'REWORK' and any('Duplicate artifact' in i for i in reuse_ticket['issues'])

        for stg in ('character', 'scene', 'prop', 'voice', 'sound'):
            f = ep / f'{stg}-bible.md'
            f.write_text(f'Detailed {stg} specification and visual continuity rules.')
            approve(stg, f)

        # R4. Dynamic dependency set: adding scene-02.json invalidates storyboard in resume
        scenes = ep / 'scenes'
        scenes.mkdir()
        def write_scene(num):
            (scenes / f'scene-{num:02}.json').write_text(json.dumps(dict(
                scene=dict(id=f'S{num:02}', name=f'Scene {num}', description='Test scene'),
                shots=[dict(id=f'S{num:02}-001', scene=f'S{num:02}', kind='t2v', duration=3,
                            prompt='Wide shot of rain street', use_prev_last_frame_as_first=False)],
            )))
            (scenes / f'scene-{num:02}.md').write_text(f'# Scene {num} visual notes')

        write_scene(1)
        sb_note = ep / 'storyboard-notes.md'
        sb_note.write_text('Storyboard notes for scene 1 with timing and camera movement.')
        approve('storyboard', sb_note)
        assert json.loads(cli('resume'))['stages']['storyboard']['status'] == 'DONE'

        write_scene(2)
        assert json.loads(cli('resume'))['stages']['storyboard']['status'] == 'READY', 'Adding scene-02 must invalidate storyboard'
        approve('storyboard', sb_note)
        assert json.loads(cli('resume'))['stages']['storyboard']['status'] == 'DONE'

        # R5. Targeted invalidation: changing subtitle_options keeps upstream DONE, changing duration invalidates creative
        plan.write_text(json.dumps(dict(base_plan, subtitle_options=dict(color='#FFE600', size=42))))
        stages_after_sub = json.loads(cli('resume'))['stages']
        for upstream in ('creative', 'script', 'character', 'scene', 'prop', 'voice', 'sound', 'storyboard'):
            assert stages_after_sub[upstream]['status'] == 'DONE', f'{upstream} should not invalidate on subtitle_options change'

        plan.write_text(json.dumps(dict(base_plan, duration=12)))
        assert json.loads(cli('resume'))['stages']['creative']['status'] == 'READY'
        plan.write_text(json.dumps(base_plan))

        # R6. Production gate vs preview & real image/audio output verification
        adapter = root / 'dummy_adapter.py'
        adapter.write_text("""import json, sys, subprocess
from pathlib import Path
d = json.load(sys.stdin)
p = d['request']
mode = Path('adapter_mode').read_text().strip() if Path('adapter_mode').exists() else 'noop'
if mode == 'real_image' and d['stage'] == 'image':
    out = Path(p['directory']) / (p['name'] + '.png')
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=180x320', '-frames:v', '1', str(out)], check=True)
elif mode == 'real_audio' and d['stage'] == 'speech':
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc', '-t', '1', p['output']], check=True)
elif mode == 'fake_audio' and d['stage'] == 'speech':
    Path(p['output']).write_text('not an audio stream')
print('{}')
""")
        cfg_dir = root / '.config/viral-video'
        cfg_dir.mkdir(parents=True)
        (cfg_dir / 'providers.json').write_text(json.dumps(dict(
            defaults=dict(image='dummy', speech='dummy'),
            adapters=dict(dummy=dict(command=[sys.executable, str(adapter)], capabilities=['image', 'speech'])),
        )))
        img_req = root / 'img.json'
        img_req.write_text(json.dumps(dict(prompt='probe', directory=str(root), name='frame')))
        (root / 'frame-old.txt').write_text('stale text file')
        # Preview with noop adapter must reject stale frame-old.txt
        cli('preview', 'image', img_req, fail=True)
        # Preview with real PNG generation must succeed
        (root / 'adapter_mode').write_text('real_image')
        cli('preview', 'image', img_req)
        assert (root / 'frame.png').is_file()
        # Running again with noop must reject unchanged frame.png as stale
        (root / 'adapter_mode').write_text('noop')
        cli('preview', 'image', img_req, fail=True)

        # Production run image when creative is READY (no active visual stage) must be blocked
        plan.write_text(json.dumps(dict(base_plan, duration=9)))
        cli('run', 'image', img_req, fail=True)
        plan.write_text(json.dumps(base_plan))

        # Audio contract rejects fake text file, accepts valid wav
        aud_req = root / 'aud.json'
        aud_req.write_text(json.dumps(dict(text='hello', voice='v1', output=str(root / 'out.wav'))))
        (root / 'adapter_mode').write_text('fake_audio')
        cli('preview', 'speech', aud_req, fail=True)
        (root / 'adapter_mode').write_text('real_audio')
        cli('preview', 'speech', aud_req)

        # R7. Rework counter does NOT reset after ERROR
        rev_ep = root / 'projects/revtest/episode-001'
        rev_ep.mkdir(parents=True)
        rev_plan = rev_ep.parent / 'creative_plan.json'
        rev_plan.write_text(json.dumps(base_plan))
        def rcli(*args, fail=False):
            p = sp.run([V / 'scripts/viral', 'revtest', *args], cwd=root, env=env, capture_output=True, text=True, timeout=60)
            assert bool(p.returncode) == fail, (args, p.stdout, p.stderr)
            return p.stdout
        t0 = json.loads(rcli('finish', 'creative', rev_plan))
        r0 = root / 'r0.json'
        r0.write_text(json.dumps(dict(id=t0['id'], verdict='PASS', evidence={k: f'Checked creative {k}' for k in t0['criteria']})))
        assert json.loads(rcli('assess', 'creative', r0))['status'] == 'PASS'
        rev_script = rev_ep / 'script.md'
        rev_script.write_text('First draft of script with weak opening.')
        t1 = json.loads(rcli('finish', 'script', rev_script))
        assert t1['attempt'] == 1
        r1 = root / 'r1.json'
        r1.write_text(json.dumps(dict(id=t1['id'], verdict='REWORK',
            evidence={k: f'Checked draft 1 {k}' for k in t1['criteria']},
            fixes=[dict(target='opening', problem='weak', change='add hook')])))
        w1 = json.loads(rcli('assess', 'script', r1))
        assert w1['status'] == 'REWORK' and w1.get('revision_id')
        # Inject an ERROR inspection record between reworks via failing reviewer
        err_adapter = root / 'err_rev.py'
        err_adapter.write_text('import sys; sys.exit(9)')
        (cfg_dir / 'providers.json').write_text(json.dumps(dict(
            adapters=dict(broken=dict(command=[sys.executable, str(err_adapter)], capabilities=['quality']))
        )))
        (cfg_dir / 'preferences.json').write_text(json.dumps(dict(quality=dict(reviewer='broken'))))
        rev_script.write_text('Second draft still needs improvement.')
        e1 = json.loads(rcli('finish', 'script', rev_script))
        assert e1['status'] == 'ERROR'
        # Remove broken reviewer and submit REWORK #2 -> attempt must be 2 (not reset to 1!)
        (cfg_dir / 'preferences.json').unlink()
        rev_script.write_text('Second draft adjusted after error recovery.')
        t2 = json.loads(rcli('finish', 'script', rev_script))
        assert t2['attempt'] == 2 and t2.get('revision_id') == w1['revision_id']
        r2 = root / 'r2.json'
        r2.write_text(json.dumps(dict(id=t2['id'], verdict='REWORK',
            evidence={k: f'Checked draft 2 {k}' for k in t2['criteria']},
            fixes=[dict(target='middle', problem='flat', change='raise stakes')])))
        assert json.loads(rcli('assess', 'script', r2))['status'] == 'REWORK'
        rev_script.write_text('Third draft exceeding rework limit.')
        t3 = json.loads(rcli('finish', 'script', rev_script))
        assert t3['attempt'] == 3
        r3 = root / 'r3.json'
        r3.write_text(json.dumps(dict(id=t3['id'], verdict='REWORK',
            evidence={k: f'Checked draft 3 {k}' for k in t3['criteria']},
            fixes=[dict(target='ending', problem='rushed', change='extend beat')])))
        assert json.loads(rcli('assess', 'script', r3))['status'] == 'ESCALATED'

        # R8. Late-added legacy episode-002 migrates cleanly after project DB already exists
        ledger.events(ep)
        ep2 = ep.parent / 'episode-002'
        ep2.mkdir()
        old2 = ep2 / 'production.db'
        db = sqlite3.connect(old2)
        db.execute('CREATE TABLE events(ts REAL,shot TEXT,provider TEXT,stage TEXT,data TEXT)')
        db.execute("INSERT INTO events VALUES(1,'S01-001','happywan','video','{\"task_id\":\"late-1\"}')")
        db.commit()
        db.close()
        out_mig = json.loads(cli('migrate', extra_env=dict(VIRAL_EPISODE='002')))
        assert 'episode-002' in out_mig['backups']
        assert len(ledger.events(ep2)) == 1 and ledger.events(ep2)[0]['detail']['task_id'] == 'late-1'
        assert not old2.exists() and (ep2 / 'before-v2/original.sqlite.bak').is_file()

        # R9. Frozen plan locks concrete model_id when VIRAL_BL_MODEL changes
        tempbin = root / 'bin'
        tempbin.mkdir()
        (tempbin / 'bl').symlink_to('/usr/bin/true')
        old_env = dict(os.environ)
        try:
            os.environ.update(HOME=str(root), VIRAL_PROVIDERS_FILE=str(root / 'empty.json'),
                              VIRAL_SERVICES='{}', PATH=str(tempbin) + ':' + os.environ['PATH'])
            def preview_model(model_name):
                os.environ['VIRAL_BL_MODEL'] = model_name
                return compiler.compile_batch(
                    ep,
                    dict(scenes=[dict(id='S01')], shots=[dict(id='S01-001', scene='S01', duration=4, prompt='Sky')]),
                    {},
                    {'S01-001': dict(kind='t2v', model='happywan', input='fixed')},
                    ['S01-001'],
                    dict(ratio='9:16', resolution='720P'),
                )
            p1, p2 = preview_model('model-alpha'), preview_model('model-beta')
            assert p1['S01-001']['model_id'] == 'model-alpha'
            assert p2['S01-001']['model_id'] == 'model-beta'
            assert p1 != p2
        finally:
            os.environ.clear()
            os.environ.update(old_env)


        # R10. Unified VIRAL_CONFIG_DIR and XDG_CONFIG_HOME resolution + write guard
        custom_cfg = root / 'my-config'
        custom_cfg.mkdir()
        (custom_cfg / 'providers.json').write_text(json.dumps(dict(
            adapters=dict(custom_probe=dict(command=[sys.executable, str(adapter)], capabilities=['text']))
        )))
        paths_out = json.loads(cli('paths', extra_env=dict(VIRAL_CONFIG_DIR=str(custom_cfg))))
        assert Path(paths_out['config']) == custom_cfg.resolve()
        provs_out = json.loads(cli('providers', extra_env=dict(VIRAL_CONFIG_DIR=str(custom_cfg))))
        assert 'custom_probe' in provs_out
        # Workspace inside VIRAL_CONFIG_DIR must be rejected by safe()
        cli('paths', fail=True, extra_env=dict(VIRAL_CONFIG_DIR=str(custom_cfg), VIRAL_PROJECTS_DIR=str(custom_cfg)))
        # XDG_CONFIG_HOME fallback when VIRAL_CONFIG_DIR is unset
        xdg_root = root / 'xdg-home'
        xdg_paths = json.loads(cli('paths', extra_env=dict(XDG_CONFIG_HOME=str(xdg_root))))
        assert Path(xdg_paths['config']) == (xdg_root / 'viral-video').resolve()

        # R11. Auto-viewer refreshes silently at visual milestones and respects VIRAL_AUTO_VIEWER=0
        viewer_path = ep / 'viewer.html'
        viewer_path.unlink(missing_ok=True)
        compiled_out = json.loads(cli('compile'))
        assert 'compiled' in compiled_out or 'reused' in compiled_out
        assert viewer_path.is_file() and '<!doctype html>' in viewer_path.read_text().lower()
        viewer_path.unlink()
        json.loads(cli('compile', extra_env=dict(VIRAL_AUTO_VIEWER='0')))
        assert not viewer_path.exists()
        json.loads(cli('storyboard', 'animatic'))
        assert viewer_path.is_file() and 'S01-001' in viewer_path.read_text()


def check_distribution_archive():
    from native import restore_executables
    from distribution import EXECUTABLES
    manifest = json.loads((ROOT / '.antigravity-plugin/marketplace.json').read_text())['plugins'][0]
    archive = ROOT / 'dist' / f"viral-video-{manifest['version']}.zip"
    assert archive.is_file(), f'Missing archive {archive}'
    with tempfile.TemporaryDirectory() as t:
        out = Path(t).resolve() / 'plugin'
        with zipfile.ZipFile(archive) as z:
            z.extractall(out)
        restore_executables(out)
        skill = out / 'skills/viral-video'
        assert not (skill / 'scripts/spark').exists()
        for rel in EXECUTABLES:
            target = skill / rel
            assert target.is_file(), f'Missing executable {rel}'
            assert os.access(target, os.X_OK), f'Not executable after restore: {rel}'
            assert stat.S_IMODE(target.stat().st_mode) == 0o755
        # Execute unpacked CLI in an isolated workspace
        ws = Path(t).resolve() / 'workspace'
        ws.mkdir()
        res = sp.run([skill / 'scripts/viral', 'probe', 'check'], cwd=ws,
                     env=dict(PATH=os.environ['PATH'], HOME=str(ws),
                              PYTHONPATH=str(Path(__import__('PIL').__file__).parents[1])),
                     capture_output=True, text=True, timeout=30)
        assert res.returncode == 0, (res.stdout, res.stderr)
        info = json.loads(res.stdout)
        assert info['version'] == manifest['version'] == '3.0.2'


if __name__ == '__main__':
    check_static_architecture()
    check_runtime_regressions()
    check_distribution_archive()
    print('PASS architecture boundaries, zero legacy runtime, dynamic deps, targeted invalidation, contracts, rework budget, late migration, frozen model_id and archive execution')
