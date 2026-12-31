"""Automated 5-tier strict tree architecture guardian and v4.0 runtime regression suite."""
import ast
import json
import os
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V = Path(os.getenv("TEST_VIRAL_DIR", ROOT / "plugins/viral-video/skills/viral-video"))
PKG = V / "viral_video"
sys.path.insert(0, str(V))
sys.path.insert(0, str(ROOT / "tools"))

# Strict 5-Tier Tree Adjacency Matrix (Top -> Down only; zero horizontal sibling edges!)
ALLOWED_PACKAGE_DEPS: dict[str, set[str]] = {
    "cli": {"application", "core"},
    "application": {"creation", "quality", "media", "presentation", "adapters", "storage", "probing", "domain", "ports", "core"},
    "creation": {"domain", "core"},
    "quality": {"storage", "probing", "domain", "core"},
    "media": {"storage", "probing", "domain", "core"},
    "presentation": {"core"},
    "adapters": {"probing", "ports", "core"},
    "storage": {"probing", "domain", "core"},
    "probing": {"ports", "core"},
    "domain": {"core"},
    "ports": set(),
    "core": set(),
}


def check_static_architecture() -> None:
    assert "(references/architecture.md)" in (V / "SKILL.md").read_text()
    assert (V / "references/architecture.md").is_file()
    # 1. Single public CLI entry under scripts/, zero legacy directories or duplicate configs
    scripts = sorted(p.name for p in (V / "scripts").iterdir() if not p.name.startswith("."))
    assert scripts == ["viral"], f"Expected only scripts/viral, found {scripts}"
    for forbidden in (
        V / "lib",
        V / "scripts/spark",
        V / "viral_video/migrations",
        V / "references/studio",
        V / "references/y2k-voice-adapter.md",
        V / "config/workflows.json",
    ):
        assert not forbidden.exists(), f"Legacy/duplicate path must not exist: {forbidden.relative_to(V)}"

    quality_cfg = json.loads((V / "config/quality.json").read_text(encoding="utf-8"))
    assert "modes" not in quality_cfg, "Mode quality criteria must live exclusively in modes/<mode>/quality.json"

    # 2. Only 2 executable Python entrypoints (__main__): cli.py root + isolated concurrent worker.py
    mains = sorted(str(p.relative_to(V)) for p in PKG.rglob("*.py") if "__main__" in p.read_text(encoding="utf-8"))
    assert mains == ["viral_video/application/worker.py", "viral_video/cli.py"], f"Unexpected __main__ entrypoints: {mains}"

    # 3. Single config directory source of truth
    for p in PKG.rglob("*.py"):
        if p == PKG / "core/settings.py":
            continue
        assert ".config/viral-video" not in p.read_text(encoding="utf-8"), f"Hardcoded .config/viral-video in {p.relative_to(V)}"

    # 4. Zero third-party Python pip dependencies beyond Pillow (PIL)
    stdlib = sys.stdlib_module_names
    for p in sorted(PKG.rglob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in stdlib or top in {"viral_video", "PIL"}, f"Forbidden 3rd-party import {top!r} in {p.relative_to(V)}"
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                top = node.module.split(".")[0]
                assert top in stdlib or top in {"viral_video", "PIL"}, f"Forbidden 3rd-party import {top!r} in {p.relative_to(V)}"

    # 5. Zero os.exec* trampolines and zero boomerang subprocess calls to scripts/viral
    for p in sorted(PKG.rglob("*.py")):
        text = p.read_text(encoding="utf-8")
        assert "os.exec" not in text, f"Process trampoline os.exec* forbidden in {p.relative_to(V)}"
        if p != PKG / "creation/storyboard.py":
            assert "scripts/viral" not in text, f"Recursive boomerang reference to scripts/viral forbidden in {p.relative_to(V)}"

    # 6. Strict 5-Tier Tree dependency graph + intra-package sibling isolation + cycle freedom
    edges: dict[str, list[str]] = {}
    for p in sorted(PKG.rglob("*.py")):
        mod = "viral_video." + ".".join(p.relative_to(PKG).with_suffix("").parts)
        if mod.endswith(".__init__"):
            mod = mod[:-9]
        tree = ast.parse(p.read_text(encoding="utf-8"))
        imps: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("viral_video"):
                for alias in node.names:
                    cand = node.module + "." + alias.name
                    rel_cand = PKG / Path(*cand.split(".")[1:])
                    if rel_cand.with_suffix(".py").is_file() or (rel_cand / "__init__.py").is_file():
                        imps.add(cand)
                    else:
                        imps.add(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("viral_video"):
                        imps.add(alias.name)
        imps.discard(mod)
        edges[mod] = sorted(imps)

    def pkg_of(m: str) -> str:
        parts = m.split(".")
        return parts[1] if len(parts) > 1 else "root"

    for mod, imps in edges.items():
        src_pkg = pkg_of(mod)
        if src_pkg == "root":
            continue
        assert src_pkg in ALLOWED_PACKAGE_DEPS, f"Unregistered package tier: {src_pkg}"
        for imp in imps:
            dst_pkg = pkg_of(imp)
            if dst_pkg != src_pkg:
                assert dst_pkg in ALLOWED_PACKAGE_DEPS[src_pkg], (
                    f"Tree boundary violation: {mod} [{src_pkg}] -> {imp} [{dst_pkg}] "
                    f"(allowed for {src_pkg}: {sorted(ALLOWED_PACKAGE_DEPS[src_pkg])})"
                )

    # Intra-package sibling isolation checks
    assert "viral_video.application.workflow" not in edges.get("viral_video.application.production", [])
    assert "viral_video.application.production" not in edges.get("viral_video.application.workflow", [])
    media_ops = {
        f"viral_video.media.{n}"
        for n in ("media_prep", "kenburns", "stitch", "timeline", "subtitle_designer", "deliver", "physics_probe")
    }
    for op in media_ops:
        bad = set(edges.get(op, [])) & (media_ops - {op})
        assert not bad, f"Horizontal sibling coupling inside media/: {op} -> {sorted(bad)}"
    quality_leaves = {f"viral_video.quality.{n}" for n in ("approval", "asset_check", "verify")}
    for ql in quality_leaves:
        bad = set(edges.get(ql, [])) & (quality_leaves | {"viral_video.quality.inspection"})
        assert not bad, f"Quality leaf coupling violation: {ql} -> {sorted(bad)}"

    # Fractal 3-tier Adapter -> Provider -> Model sub-tree guardrails
    assert not (PKG / "adapters/bailian").exists(), "Legacy Bash wrapper adapters/bailian must not exist"
    for mod, imps in edges.items():
        if not mod.startswith("viral_video.adapters"):
            bypassed = [i for i in imps if i.startswith("viral_video.adapters.")]
            assert not bypassed, f"Upper tier bypassed adapters root facade: {mod} -> {bypassed}"

    modality_branches = {f"viral_video.adapters.{n}" for n in ("video", "multimodal", "review")}
    for mb in modality_branches:
        bad = set(edges.get(mb, [])) & ((modality_branches - {mb}) | {"viral_video.adapters.router"})
        assert not bad, f"Modality adapter sibling/upward violation: {mb} -> {sorted(bad)}"

    provider_mods = {m for m in edges if m.startswith("viral_video.adapters.providers.")}
    adapter_upper = modality_branches | {"viral_video.adapters", "viral_video.adapters.router"}
    for pm in provider_mods:
        upward = [i for i in edges.get(pm, []) if i in adapter_upper or i.startswith("viral_video.probing")]
        assert not upward, f"Provider layer upward coupling violation: {pm} -> {upward}"

    vendor_branches = {
        f"viral_video.adapters.providers.{v}" for v in ("bailian", "volc_ark", "minimax", "openai", "command", "agent")
    }
    for vb in vendor_branches:
        bad = set(edges.get(vb, [])) & ((vendor_branches - {vb}) | {"viral_video.adapters.providers.registry"})
        assert not bad, f"Vendor provider sibling/upward violation: {vb} -> {sorted(bad)}"

    for model_mod in (m for m in edges if m.startswith("viral_video.adapters.models")):
        bad_imps = [
            i
            for i in edges.get(model_mod, [])
            if i.startswith("viral_video.adapters.") and not i.startswith("viral_video.adapters.models")
        ]
        assert not bad_imps, f"Declarative models leaf upward import violation: {model_mod} -> {bad_imps}"

    forbidden_io_calls = {"open", "read_text", "read_bytes", "write_text", "write_bytes"}
    for model_file in sorted((PKG / "adapters/models").rglob("*.py")):
        models_ast = ast.parse(model_file.read_text(encoding="utf-8"))
        for node in ast.walk(models_ast):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + (
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                )
                assert not any(
                    n and n.split(".")[0] in ("subprocess", "urllib", "http", "socket", "pathlib") for n in names
                ), f"{model_file.relative_to(V)} must remain pure declarative with zero I/O/subprocess/HTTP imports"
            elif isinstance(node, ast.Call):
                fn_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else None
                )
                assert fn_name not in forbidden_io_calls, (
                    f"File I/O call {fn_name!r} forbidden in Sub-tier 3.3 leaf {model_file.relative_to(V)}"
                )

    for pure_domain_name in ("sync.py", "storyboard.py", "render_graph.py", "physics.py"):
        dom_file = PKG / "domain" / pure_domain_name
        dom_ast = ast.parse(dom_file.read_text(encoding="utf-8"))
        for node in ast.walk(dom_ast):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + (
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                )
                assert not any(n and n.split(".")[0] in ("subprocess", "urllib", "pathlib") for n in names), (
                    f"Pure domain leaf {dom_file.relative_to(V)} must not import filesystem/subprocess/HTTP modules"
                )
            elif isinstance(node, ast.Call):
                fn_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else None
                )
                assert fn_name not in forbidden_io_calls, (
                    f"File I/O call {fn_name!r} forbidden in pure domain leaf {dom_file.relative_to(V)}"
                )

    # Cycle detection (DFS 3-color)
    color: dict[str, int] = {}

    def dfs(node: str, trail: list[str]) -> None:
        color[node] = 1
        for nxt in edges.get(node, []):
            if nxt not in edges:
                continue
            if color.get(nxt) == 1:
                raise AssertionError(f"Circular import detected: {' -> '.join(trail + [nxt])}")
            if color.get(nxt, 0) == 0:
                dfs(nxt, trail + [nxt])
        color[node] = 2

    for mod in edges:
        if color.get(mod, 0) == 0:
            dfs(mod, [mod])

    # 7. Zero import-time side effects across all modules when environment is clean
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("VIRAL_")}
    probe_code = (
        "import sys; from pathlib import Path; "
        f"pkg = Path({str(PKG)!r}); sys.path.insert(0, {str(V)!r}); "
        "[__import__('viral_video.' + '.'.join(p.relative_to(pkg).with_suffix('').parts).removesuffix('.__init__')) "
        "for p in sorted(pkg.rglob('*.py')) if p.name != '__init__.py']"
    )
    res_imp = sp.run([sys.executable, "-B", "-c", probe_code], env=clean_env, capture_output=True, text=True, timeout=30)
    assert res_imp.returncode == 0, f"Import-time side effect failure:\n{res_imp.stderr}"

    # 8. Mode packs, style packs, and craft references present
    expected_modes = {"drama", "cinematic", "commercial", "documentary", "educational", "atmospheric"}
    actual_modes = {p.name for p in (V / "modes").iterdir() if p.is_dir()}
    assert actual_modes == expected_modes, f"Missing mode packs: {expected_modes - actual_modes}"
    expected_camera_stages = {"storyboard", "compile", "animatic", "review", "editing", "quality"}
    assert set((quality_cfg.get("camera") or {}).keys()) == expected_camera_stages, "Unexpected camera criteria stages"
    for mode_name in expected_modes:
        for fname in ("MODE.md", "CAMERA.md", "AUDIO.md", "workflow.json", "quality.json"):
            assert (V / "modes" / mode_name / fname).is_file(), f"Missing modes/{mode_name}/{fname}"
        mq = json.loads((V / "modes" / mode_name / "quality.json").read_text(encoding="utf-8"))
        assert mq.get("default") and mq.get("camera"), f"Missing default/camera rule in modes/{mode_name}/quality.json"
    assert (V / "config/models/evidence.json").is_file() and (V / "config/models/capability_schema.json").is_file()
    assert (V / "config/physics_rules.json").is_file() and (V / "config/physics_schema.json").is_file()
    for fname in ("STYLE.md", "style.json", "quality.json", "audio.md", "typography.md"):
        assert (V / "styles/y2k-tv-commercial" / fname).is_file(), f"Missing y2k style file {fname}"
    for craft in ("screenwriting.md", "art_direction.md", "cinematography.md", "review_rubric.md", "physical_reality.md"):
        assert (V / "references/craft" / craft).is_file(), f"Missing references/craft/{craft}"
    for cam_doc in (
        "README.md",
        "shot_language.md",
        "camera_movement.md",
        "composition.md",
        "optics_focus.md",
        "blocking.md",
        "shot_sequence.md",
        "prompt_patterns.md",
        "motion_quality.md",
        "examples.md",
    ):
        assert (V / "references/craft/camera" / cam_doc).is_file(), f"Missing references/craft/camera/{cam_doc}"

    # 9. Full-skill zero legacy/dead string hygiene across ALL .py, .md, .json, .sh files (including NOTICE.md)
    legacy_re = re.compile(
        r"(?:SPARK_VIDEO_|VIDEOGEN_|spark-video|spark <P>|\bvideogen\b|shanyin|\.spark-video|before-v2|"
        r"render --shot --shot|was bl|\buv run\b|scripts/spark|render_shot\.py|render_all\.py|gate\.py|"
        r"scripts/env\.sh|storyboard\.py|subtitle_designer\.py|deliver\.py|media_prep\.py|timeline\.py|"
        r"kenburns\.py|\bGATE\s*[0-4]\b)",
        re.IGNORECASE,
    )
    for f in sorted(V.rglob("*")):
        if not f.is_file() or "__pycache__" in f.parts or "vendor" in f.parts:
            continue
        if f.suffix in (".py", ".md", ".json", ".sh", ".mjs", ".html") or f.name == "viral":
            hits = legacy_re.findall(f.read_text(encoding="utf-8", errors="replace"))
            assert not hits, f"Legacy residue in {f.relative_to(V)}: {hits}"

    notice_text = (V / "NOTICE.md").read_text(encoding="utf-8")
    assert "marked" in notice_text and "Christopher Jeffrey" in notice_text and "MIT" in notice_text
    assert "spark-video" not in notice_text.lower()


def check_runtime_regressions() -> None:
    from viral_video.application import compiler
    from viral_video.storage import ledger

    with tempfile.TemporaryDirectory() as t:
        root = Path(t).resolve()
        ep = root / "projects/test/episode-001"
        ep.mkdir(parents=True)
        plan = ep.parent / "creative_plan.json"
        base_plan = dict(
            duration=6,
            primary="drama",
            secondary=[],
            dialogue=False,
            narration=False,
            subtitles=True,
            production_mode="drama",
            subtitle_options=dict(color="#FFFFFF"),
            allow_empty_assets=True,
            allow_empty_assets_reason="architecture regression fixture",
        )
        plan.write_text(json.dumps(base_plan), encoding="utf-8")
        env = dict(
            PATH=os.environ["PATH"],
            HOME=str(root),
            VIRAL_PROJECTS_DIR=str(root / "projects"),
            PYTHONPATH=str(Path(__import__("PIL").__file__).parents[1]),
        )

        def cli(*args, fail=False, extra_env=None):
            run_env = dict(env, **(extra_env or {}))
            p = sp.run([V / "scripts/viral", "test", *args], cwd=root, env=run_env, capture_output=True, text=True, timeout=60)
            assert bool(p.returncode) == fail, (args, p.stdout[-400:], p.stderr[-600:])
            return p.stdout

        def approve(stage, file_path):
            ticket = json.loads(cli("finish", stage, file_path))
            assert ticket["status"] == "PENDING", ticket
            res = root / f"res-{stage}.json"
            res.write_text(
                json.dumps(
                    dict(
                        id=ticket["id"],
                        verdict="PASS",
                        evidence={k: f"Verified concrete {stage} criterion {k}" for k in ticket["criteria"]},
                        responses=[f"Addressed warning for {stage}: {w}" for w in ticket["warnings"]],
                    )
                ),
                encoding="utf-8",
            )
            out = json.loads(cli("assess", stage, res))
            assert out["status"] == "PASS", out
            return out

        # R1. Unified gate rejects 1-byte fake MP4
        (ep / "final").mkdir()
        (ep / "final/empty.mp4").write_text("x", encoding="utf-8")
        (ep / "viewer.html").write_text("x", encoding="utf-8")
        gate_out = json.loads(cli("gate", "check", "final", fail=True))
        assert gate_out["passed"] is False

        # R2. Reject placeholder evidence ('xxxxx' & identical across criteria)
        ticket = json.loads(cli("finish", "creative", plan))
        assert ticket["status"] == "PENDING"
        bad_ev = root / "bad-ev.json"
        bad_ev.write_text(json.dumps(dict(id=ticket["id"], verdict="PASS", evidence={k: "xxxxx" for k in ticket["criteria"]})), encoding="utf-8")
        cli("assess", "creative", bad_ev, fail=True)
        dup_ev = root / "dup-ev.json"
        dup_ev.write_text(
            json.dumps(dict(id=ticket["id"], verdict="PASS", evidence={k: "Same repeated sentence across keys" for k in ticket["criteria"]})),
            encoding="utf-8",
        )
        cli("assess", "creative", dup_ev, fail=True)
        approve("creative", plan)

        # R3. Reject 1-byte placeholder text and cross-stage reused file
        tiny = root / "tiny.txt"
        tiny.write_text("x", encoding="utf-8")
        tiny_ticket = json.loads(cli("finish", "script", tiny))
        assert tiny_ticket["status"] == "REWORK" and any("Placeholder" in i for i in tiny_ticket["issues"])

        script_file = ep / "script.md"
        script_file.write_text("Scene 1: Protagonist enters the station and spots the envelope.", encoding="utf-8")
        approve("script", script_file)

        reuse_ticket = json.loads(cli("finish", "character", script_file))
        assert reuse_ticket["status"] == "REWORK" and any("Duplicate artifact" in i for i in reuse_ticket["issues"])

        for stg in ("character", "scene", "prop", "voice", "sound"):
            f = ep / f"{stg}-bible.md"
            f.write_text(f"Detailed {stg} specification and visual continuity rules.", encoding="utf-8")
            approve(stg, f)

        # R4. Dynamic dependency set: adding scene-02.json invalidates storyboard in resume
        scenes = ep / "scenes"
        scenes.mkdir()

        def write_scene(num: int) -> None:
            (scenes / f"scene-{num:02}.json").write_text(
                json.dumps(
                    dict(
                        scene=dict(id=f"S{num:02}", name=f"Scene {num}", description="Test scene"),
                        shots=[
                            dict(
                                id=f"S{num:02}-001",
                                scene=f"S{num:02}",
                                kind="t2v",
                                duration=3,
                                prompt="Wide shot of rain street",
                                use_prev_last_frame_as_first=False,
                            )
                        ],
                    )
                ),
                encoding="utf-8",
            )
            (scenes / f"scene-{num:02}.md").write_text(f"# Scene {num} visual notes", encoding="utf-8")

        write_scene(1)
        sb_note = ep / "storyboard-notes.md"
        sb_note.write_text("Storyboard notes for scene 1 with timing and camera movement.", encoding="utf-8")
        approve("storyboard", sb_note)
        assert json.loads(cli("resume"))["stages"]["storyboard"]["status"] == "DONE"

        write_scene(2)
        assert json.loads(cli("resume"))["stages"]["storyboard"]["status"] == "READY"
        approve("storyboard", sb_note)
        assert json.loads(cli("resume"))["stages"]["storyboard"]["status"] == "DONE"

        # R5. Targeted invalidation: changing subtitle_options keeps upstream DONE, changing duration invalidates creative
        plan.write_text(json.dumps(dict(base_plan, subtitle_options=dict(color="#FFE600", size=42))), encoding="utf-8")
        stages_after_sub = json.loads(cli("resume"))["stages"]
        for upstream in ("creative", "script", "character", "scene", "prop", "voice", "sound", "storyboard"):
            assert stages_after_sub[upstream]["status"] == "DONE", f"{upstream} should not invalidate on subtitle_options change"

        plan.write_text(json.dumps(dict(base_plan, duration=12)), encoding="utf-8")
        assert json.loads(cli("resume"))["stages"]["creative"]["status"] == "READY"
        plan.write_text(json.dumps(base_plan), encoding="utf-8")

        # R6. Production gate vs preview & real image/audio output verification
        adapter = root / "dummy_adapter.py"
        adapter.write_text(
            """import json, sys, subprocess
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
""",
            encoding="utf-8",
        )
        cfg_dir = root / ".config/viral-video"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "providers.json").write_text(
            json.dumps(
                dict(
                    defaults=dict(image="dummy", speech="dummy"),
                    adapters=dict(dummy=dict(command=[sys.executable, str(adapter)], capabilities=["image", "speech"])),
                )
            ),
            encoding="utf-8",
        )
        img_req = root / "img.json"
        img_req.write_text(json.dumps(dict(prompt="probe", directory=str(root), name="frame")), encoding="utf-8")
        (root / "frame-old.txt").write_text("stale text file", encoding="utf-8")
        cli("preview", "image", img_req, fail=True)
        (root / "adapter_mode").write_text("real_image", encoding="utf-8")
        cli("preview", "image", img_req)
        assert (root / "frame.png").is_file()
        (root / "adapter_mode").write_text("noop", encoding="utf-8")
        cli("preview", "image", img_req, fail=True)

        plan.write_text(json.dumps(dict(base_plan, duration=9)), encoding="utf-8")
        cli("run", "image", img_req, fail=True)
        plan.write_text(json.dumps(base_plan), encoding="utf-8")

        aud_req = root / "aud.json"
        aud_req.write_text(json.dumps(dict(text="hello", voice="v1", output=str(root / "out.wav"))), encoding="utf-8")
        (root / "adapter_mode").write_text("fake_audio", encoding="utf-8")
        cli("preview", "speech", aud_req, fail=True)
        (root / "adapter_mode").write_text("real_audio", encoding="utf-8")
        cli("preview", "speech", aud_req)

        # R7. Rework counter does NOT reset after ERROR
        rev_ep = root / "projects/revtest/episode-001"
        rev_ep.mkdir(parents=True)
        rev_plan = rev_ep.parent / "creative_plan.json"
        rev_plan.write_text(json.dumps(base_plan), encoding="utf-8")

        def rcli(*args, fail=False):
            p = sp.run([V / "scripts/viral", "revtest", *args], cwd=root, env=env, capture_output=True, text=True, timeout=60)
            assert bool(p.returncode) == fail, (args, p.stdout, p.stderr)
            return p.stdout

        t0 = json.loads(rcli("finish", "creative", rev_plan))
        r0 = root / "r0.json"
        r0.write_text(json.dumps(dict(id=t0["id"], verdict="PASS", evidence={k: f"Checked creative {k}" for k in t0["criteria"]})), encoding="utf-8")
        assert json.loads(rcli("assess", "creative", r0))["status"] == "PASS"

        rev_script = rev_ep / "script.md"
        rev_script.write_text("First draft of script with weak opening.", encoding="utf-8")
        t1 = json.loads(rcli("finish", "script", rev_script))
        assert t1["attempt"] == 1
        r1 = root / "r1.json"
        r1.write_text(
            json.dumps(
                dict(
                    id=t1["id"],
                    verdict="REWORK",
                    evidence={k: f"Checked draft 1 {k}" for k in t1["criteria"]},
                    fixes=[dict(target="opening", problem="weak", change="add hook")],
                )
            ),
            encoding="utf-8",
        )
        w1 = json.loads(rcli("assess", "script", r1))
        assert w1["status"] == "REWORK" and w1.get("revision_id")

        err_adapter = root / "err_rev.py"
        err_adapter.write_text("import sys; sys.exit(9)", encoding="utf-8")
        (cfg_dir / "providers.json").write_text(
            json.dumps(dict(adapters=dict(broken=dict(command=[sys.executable, str(err_adapter)], capabilities=["quality"])))),
            encoding="utf-8",
        )
        (cfg_dir / "preferences.json").write_text(json.dumps(dict(quality=dict(reviewer="broken"))), encoding="utf-8")
        rev_script.write_text("Second draft still needs improvement.", encoding="utf-8")
        e1 = json.loads(rcli("finish", "script", rev_script))
        assert e1["status"] == "PENDING"

        # Real open_gate ERROR (corrupted JSON artifact) must not reset rework budget or revision_id
        bad_json = rev_ep / "broken_notes.json"
        bad_json.write_text("{not-valid-json", encoding="utf-8")
        e_err = json.loads(rcli("finish", "script", rev_script, bad_json))
        assert e_err["status"] == "ERROR" and e_err["attempt"] == 2 and e_err.get("revision_id") == w1["revision_id"]
        bad_json.unlink()

        (cfg_dir / "preferences.json").unlink()
        rev_script.write_text("Second draft adjusted after error recovery.", encoding="utf-8")
        t2 = json.loads(rcli("finish", "script", rev_script))
        assert t2["attempt"] == 2 and t2.get("revision_id") == w1["revision_id"]
        r2 = root / "r2.json"
        r2.write_text(
            json.dumps(
                dict(
                    id=t2["id"],
                    verdict="REWORK",
                    evidence={k: f"Checked draft 2 {k}" for k in t2["criteria"]},
                    fixes=[dict(target="middle", problem="flat", change="raise stakes")],
                )
            ),
            encoding="utf-8",
        )
        assert json.loads(rcli("assess", "script", r2))["status"] == "REWORK"
        rev_script.write_text("Third draft exceeding rework limit.", encoding="utf-8")
        t3 = json.loads(rcli("finish", "script", rev_script))
        assert t3["attempt"] == 3
        r3 = root / "r3.json"
        r3.write_text(
            json.dumps(
                dict(
                    id=t3["id"],
                    verdict="REWORK",
                    evidence={k: f"Checked draft 3 {k}" for k in t3["criteria"]},
                    fixes=[dict(target="ending", problem="rushed", change="extend beat")],
                )
            ),
            encoding="utf-8",
        )
        assert json.loads(rcli("assess", "script", r3))["status"] == "ESCALATED"

        # R8. Multi-episode isolation inside single project-root production.db
        ep2 = ep.parent / "episode-002"
        ep2.mkdir()
        p_ep2 = json.loads(cli("paths", extra_env=dict(VIRAL_EPISODE="002")))
        assert Path(p_ep2["database"]) == (ep.parent / "production.db").resolve()
        assert Path(p_ep2["episode"]) == ep2.resolve()
        assert ledger.events(ep2) == []

        # R9. Frozen plan locks concrete model_id when VIRAL_BL_MODEL changes
        tempbin = root / "bin"
        tempbin.mkdir()
        (tempbin / "bl").symlink_to("/usr/bin/true")
        old_env = dict(os.environ)
        try:
            os.environ.update(
                HOME=str(root),
                VIRAL_PROVIDERS_FILE=str(root / "empty.json"),
                VIRAL_SERVICES="{}",
                PATH=str(tempbin) + ":" + os.environ["PATH"],
            )

            def preview_model(model_name: str):
                os.environ["VIRAL_BL_MODEL"] = model_name
                return compiler.compile_batch(
                    ep,
                    dict(scenes=[dict(id="S01")], shots=[dict(id="S01-001", scene="S01", duration=4, prompt="Sky")]),
                    {},
                    {"S01-001": dict(kind="t2v", model="happywan", input="fixed")},
                    ["S01-001"],
                    dict(ratio="9:16", resolution="720P"),
                )

            p1, p2 = preview_model("model-alpha"), preview_model("model-beta")
            assert p1["S01-001"]["model_id"] == "model-alpha"
            assert p2["S01-001"]["model_id"] == "model-beta"
            assert p1 != p2
        finally:
            os.environ.clear()
            os.environ.update(old_env)

        # R10. Unified VIRAL_CONFIG_DIR and XDG_CONFIG_HOME resolution + write guard
        custom_cfg = root / "my-config"
        custom_cfg.mkdir()
        (custom_cfg / "providers.json").write_text(
            json.dumps(dict(adapters=dict(custom_probe=dict(command=[sys.executable, str(adapter)], capabilities=["text"])))),
            encoding="utf-8",
        )
        paths_out = json.loads(cli("paths", extra_env=dict(VIRAL_CONFIG_DIR=str(custom_cfg))))
        assert Path(paths_out["config"]) == custom_cfg.resolve()
        provs_out = json.loads(cli("providers", extra_env=dict(VIRAL_CONFIG_DIR=str(custom_cfg))))
        assert "custom_probe" in provs_out
        cli("paths", fail=True, extra_env=dict(VIRAL_CONFIG_DIR=str(custom_cfg), VIRAL_PROJECTS_DIR=str(custom_cfg)))
        xdg_root = root / "xdg-home"
        xdg_paths = json.loads(cli("paths", extra_env=dict(XDG_CONFIG_HOME=str(xdg_root))))
        assert Path(xdg_paths["config"]) == (xdg_root / "viral-video").resolve()

        # R10b. Creative/script/storyboard external model routing: defaults to agent, strictly prioritizes user overrides
        writer_adapter = root / "writer_adapter.py"
        writer_adapter.write_text(
            "import json, sys\n"
            "d = json.load(sys.stdin)\n"
            "p = d['request']\n"
            "print(json.dumps({'text': f\"{d['stage']}::{p.get('model') or 'default'}::{p['prompt']}\"}))\n",
            encoding="utf-8",
        )
        writer_cfg = root / "writer-config"
        writer_cfg.mkdir()
        (writer_cfg / "providers.json").write_text(
            json.dumps(
                dict(
                    adapters=dict(
                        storybot=dict(
                            command=[sys.executable, str(writer_adapter)],
                            capabilities=["text"],
                            model="story-v2",
                            candidates=["story-v2", "story-v1"],
                        )
                    )
                )
            ),
            encoding="utf-8",
        )
        # Default without user configuration is host agent
        route_default = json.loads(cli("run", "creative", extra_env=dict(VIRAL_CONFIG_DIR=str(writer_cfg))))
        assert route_default["delegate"] == "agent" and route_default["provider"] == "agent"

        # User-specified providers.json default routes script to external model
        (writer_cfg / "providers.json").write_text(
            json.dumps(
                dict(
                    defaults=dict(script="storybot"),
                    adapters=dict(
                        storybot=dict(
                            command=[sys.executable, str(writer_adapter)],
                            capabilities=["text"],
                            model="story-v2",
                            candidates=["story-v2", "story-v1"],
                        )
                    ),
                )
            ),
            encoding="utf-8",
        )
        route_cfg = json.loads(cli("run", "script", extra_env=dict(VIRAL_CONFIG_DIR=str(writer_cfg))))
        assert route_cfg["delegate"] == "external" and route_cfg["profile"] == "storybot" and route_cfg["model"] == "story-v2"

        # Env override & CLI --provider/--model override beat providers.json
        route_env = json.loads(
            cli("run", "script", extra_env=dict(VIRAL_CONFIG_DIR=str(writer_cfg), VIRAL_SCRIPT_MODEL="openai:gpt-6.2-sol"))
        )
        assert route_env["delegate"] == "external" and route_env["provider"] == "openai" and route_env["model"] == "gpt-6.2-sol"

        route_cli = json.loads(
            cli(
                "run",
                "script",
                "--provider",
                "agent",
                extra_env=dict(VIRAL_CONFIG_DIR=str(writer_cfg), VIRAL_SCRIPT_MODEL="openai:gpt-6.2-sol"),
            )
        )
        assert route_cli["delegate"] == "agent"

        story_req = root / "story_req.json"
        story_out = root / "projects/test/episode-001/draft_script.md"
        story_req.write_text(json.dumps(dict(prompt="反差萌小奶猫", output=str(story_out))), encoding="utf-8")
        story_res = json.loads(
            cli(
                "preview",
                "script",
                story_req,
                "--provider",
                "storybot",
                "--model",
                "story-v1",
                extra_env=dict(VIRAL_CONFIG_DIR=str(writer_cfg)),
            )
        )
        assert story_res["text"] == "script::story-v1::反差萌小奶猫"
        assert story_out.read_text(encoding="utf-8") == "script::story-v1::反差萌小奶猫"

        # R10c. Strict precedence (user_prompt > global providers.json > project fallback > builtin) + gate audit
        gate_proj = root / "projects/route_guard"
        gate_ep = gate_proj / "episode-001"
        gate_ep.mkdir(parents=True)
        (gate_proj / "initialPrompt.md").write_text("12月简约高级穿搭，剧本请用 storybot2 来写。", encoding="utf-8")
        (gate_proj / "creative_plan.json").write_text(
            json.dumps(
                dict(
                    duration=6,
                    primary="commercial",
                    secondary=[],
                    dialogue=False,
                    narration=False,
                    subtitles=False,
                    production_mode="drama",
                    allow_empty_assets=True,
                    allow_empty_assets_reason="route guard fixture",
                )
            ),
            encoding="utf-8",
        )
        (gate_proj / "research_notes.md").write_text("Verified research notes for route guard fixture.", encoding="utf-8")
        (gate_ep / "script.md").write_text("Scene 1 script text for route guard fixture.", encoding="utf-8")
        guard_cfg = root / "guard-config"
        guard_cfg.mkdir()
        (guard_cfg / "providers.json").write_text(
            json.dumps(
                dict(
                    defaults=dict(script="storybot", video="vidglobal"),
                    adapters=dict(
                        storybot=dict(
                            command=[sys.executable, str(writer_adapter)],
                            capabilities=["text"],
                            model="story-v2",
                            candidates=["story-v2"],
                        ),
                        storybot2=dict(
                            command=[sys.executable, str(writer_adapter)],
                            capabilities=["text"],
                            model="story-alt",
                            candidates=["story-alt"],
                        ),
                        vidglobal=dict(command=[sys.executable, str(writer_adapter)], capabilities=["video"]),
                        vidproj=dict(command=[sys.executable, str(writer_adapter)], capabilities=["video"]),
                    ),
                )
            ),
            encoding="utf-8",
        )

        def cli_guard(*args: str | Path, fail: bool = False, extra_env: dict[str, str] | None = None) -> str:
            run_env = {**env, "VIRAL_CONFIG_DIR": str(guard_cfg), **(extra_env or {})}
            res = sp.run([V / "scripts/viral", "route_guard", *map(str, args)], env=run_env, cwd=root, capture_output=True, text=True, timeout=60)
            assert bool(res.returncode) == fail, (args, res.stdout[-500:], res.stderr[-500:])
            return res.stderr if fail else res.stdout

        # Agent writes production_plan.json trying to override global providers.json without user_overrides
        (gate_ep / "production_plan.json").write_text(
            json.dumps(dict(video="vidproj", services=dict(script="agent"))),
            encoding="utf-8",
        )
        chk = json.loads(cli_guard("check"))
        assert chk["global_defaults"]["script"] == "storybot"
        assert chk["effective_routes"]["script"]["profile"] == "storybot"
        assert chk["effective_routes"]["script"]["source"] == "global_config"
        assert chk["effective_routes"]["script"]["ignored_project_override"] == "agent"
        assert chk["effective_routes"]["video"]["profile"] == "vidglobal"
        assert chk["effective_routes"]["video"]["source"] == "global_config"
        assert chk.get("routing_warnings")

        mods = json.loads(cli_guard("models"))
        assert mods["effective_routes"]["script"]["profile"] == "storybot"
        assert mods["effective_routes"]["script"]["source"] == "global_config"

        # Pass creative + research (both route to agent) so script becomes READY
        c_t = json.loads(cli_guard("finish", "creative", gate_proj / "creative_plan.json"))
        c_ass = root / "guard_c.json"
        c_ass.write_text(json.dumps(dict(id=c_t["id"], verdict="PASS", evidence={k: f"Checked {k} ok" for k in c_t["criteria"]})), encoding="utf-8")
        assert json.loads(cli_guard("assess", "creative", c_ass))["status"] == "PASS"
        r_t = json.loads(cli_guard("finish", "research", gate_proj / "research_notes.md"))
        r_ass = root / "guard_r.json"
        r_ass.write_text(json.dumps(dict(id=r_t["id"], verdict="PASS", evidence={k: f"Checked {k} ok" for k in r_t["criteria"]})), encoding="utf-8")
        assert json.loads(cli_guard("assess", "research", r_ass))["status"] == "PASS"

        res_ready = json.loads(cli_guard("resume"))
        assert res_ready["ready"] == ["script"]
        assert res_ready["routes"]["script"]["profile"] == "storybot"
        assert res_ready["routes"]["script"]["source"] == "global_config"

        # Gate MUST block finish script with REWORK when external model was NOT called in logs/model_calls.jsonl
        s_blocked = json.loads(cli_guard("finish", "script", gate_ep / "script.md"))
        assert s_blocked["status"] == "REWORK", s_blocked
        assert any("model_calls.jsonl" in x for x in s_blocked["issues"]), s_blocked

        # Fake user_overrides whose quote does NOT appear in initialPrompt.md is rejected and still blocked
        (gate_ep / "production_plan.json").write_text(
            json.dumps(dict(user_overrides=dict(script=dict(model="agent", quote="不存在的伪造指令")))),
            encoding="utf-8",
        )
        fake_route = json.loads(cli_guard("run", "script"))
        assert fake_route["profile"] == "storybot" and fake_route["source"] == "global_config"
        s_fake = json.loads(cli_guard("finish", "script", gate_ep / "script.md"))
        assert s_fake["status"] in ("REWORK", "ESCALATED")
        assert any("Rejected user_overrides.script" in x for x in s_fake["issues"]), s_fake

        # Verified user_overrides with exact quote from initialPrompt.md beats global providers.json
        (gate_ep / "production_plan.json").write_text(
            json.dumps(dict(user_overrides=dict(script=dict(model="storybot2", quote="剧本请用 storybot2")))),
            encoding="utf-8",
        )
        ver_route = json.loads(cli_guard("run", "script"))
        assert ver_route["profile"] == "storybot2" and ver_route["source"] == "user_prompt"

        # Calling `run script` logs to logs/model_calls.jsonl, allowing `finish script` to proceed to PENDING -> PASS
        g_req = root / "guard_script_req.json"
        g_req.write_text(json.dumps(dict(prompt="写12月穿搭剧本")), encoding="utf-8")
        g_run = json.loads(cli_guard("run", "script", g_req))
        assert g_run["profile"] == "storybot2" and g_run["model"] == "story-alt"
        assert g_run["text"] == "script::default::写12月穿搭剧本"
        s_ok = json.loads(cli_guard("finish", "script", gate_ep / "script.md"))
        assert s_ok["status"] == "PENDING", s_ok
        s_ass = root / "guard_s.json"
        s_ass.write_text(json.dumps(dict(id=s_ok["id"], verdict="PASS", evidence={k: f"Checked {k} ok" for k in s_ok["criteria"]})), encoding="utf-8")
        assert json.loads(cli_guard("assess", "script", s_ass))["status"] == "PASS"

        # R10d. Unreadable global providers.json / preferences.json must fail loudly instead of silently falling back
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            from viral_video.storage.registry import read as reg_read

            guard_providers = guard_cfg / "providers.json"
            guard_prefs = guard_cfg / "preferences.json"
            guard_prefs.write_text(json.dumps(dict(quality=dict(reviewer="agent"))), encoding="utf-8")
            assert reg_read(guard_cfg / "missing_nonexistent.json", {"fallback": True}) == {"fallback": True}
            try:
                os.chmod(guard_providers, 0)
                os.chmod(guard_prefs, 0)
                for cmd_args in (("check",), ("models",), ("resume",)):
                    err_msg = cli_guard(*cmd_args, fail=True)
                    assert "Cannot read global providers config" in err_msg, (cmd_args, err_msg)
                try:
                    reg_read(guard_prefs, {})
                    raise AssertionError("Expected PermissionError for unreadable preferences.json")
                except PermissionError as exc:
                    assert "Cannot read JSON file" in str(exc)
            finally:
                os.chmod(guard_providers, 0o644)
                os.chmod(guard_prefs, 0o644)

        # R11. Auto-viewer refreshes silently at visual milestones, syncs shot status, and renders all 15 sections cleanly
        viewer_path = ep / "viewer.html"
        viewer_path.unlink(missing_ok=True)
        compiled_out = json.loads(cli("compile"))
        assert "compiled" in compiled_out or "reused" in compiled_out
        assert viewer_path.is_file() and "<!doctype html>" in viewer_path.read_text(encoding="utf-8").lower()
        viewer_path.unlink()
        json.loads(cli("compile", extra_env=dict(VIRAL_AUTO_VIEWER="0")))
        assert not viewer_path.exists()
        json.loads(cli("storyboard", "animatic"))
        assert viewer_path.is_file() and "S01-001" in viewer_path.read_text(encoding="utf-8")

        def extract_viewer_payload(html_text: str) -> dict:
            m = re.search(r'<script type="application/json" id="data">(.*?)</script>', html_text, re.S)
            assert m, "Missing embedded JSON data script in viewer.html"
            return json.loads(m.group(1))

        auto_payload = extract_viewer_payload(viewer_path.read_text(encoding="utf-8"))
        assert auto_payload["pipeline"]["workflow_layers"], "Expected workflow_layers from modes/<primary>/workflow.json"
        assert auto_payload["shots"] and auto_payload["shots"][0]["status"] is not None, (
            "Expected auto-refreshed viewer.html to carry fresh shot status without manual `status`"
        )

        # Enrich fixture with edge-case HTML tokens, episode-level BGM, and social_copy.md / quality_report.md delivery bundle
        (ep / "script.md").write_text("# Script\nEdge case: </script> and <!-- comment --> & symbols\n", encoding="utf-8")
        (ep / "bgm").mkdir(exist_ok=True)
        (ep / "bgm" / "ep_theme.mp3").write_bytes(b"ID3")
        deliv_dir = ep / "delivery-v1"
        deliv_dir.mkdir(exist_ok=True)
        (deliv_dir / "final.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
        (deliv_dir / "social_copy.md").write_text("## Social Copy\nReady to post!\n", encoding="utf-8")
        (deliv_dir / "quality_report.md").write_text("## Quality Report\nAll checks passed.\n", encoding="utf-8")

        cli("viewer", "--no-open")
        rich_html = viewer_path.read_text(encoding="utf-8")
        rich_payload = extract_viewer_payload(rich_html)
        assert "</script>" in rich_payload["script"] and "<!-- comment -->" in rich_payload["script"]
        assert any(b.get("source") == "episode bgm/" and b.get("name") == "ep_theme.mp3" for b in rich_payload["bgm"])
        assert rich_payload["deliveries"]
        assert rich_payload["deliveries"][0]["publish_copy_name"] == "social_copy.md"
        assert rich_payload["deliveries"][0]["qa_report_name"] == "quality_report.md"

        # Cross-episode CLI flag `--episode 002` must work without requiring VIRAL_EPISODE=002 in env
        cli("viewer", "--episode", "002", "--no-open")
        assert (ep2 / "viewer.html").is_file()
        assert extract_viewer_payload((ep2 / "viewer.html").read_text(encoding="utf-8"))["episode"] == "episode-002"

        # Execute embedded client-side viewer JS in Node (if installed) to verify zero syntax or DOM runtime errors
        node_bin = shutil.which("node")
        if node_bin:
            scripts = re.findall(r"<script(?:\s+[^>]*)?>(.*?)</script>", rich_html, re.S)
            assert len(scripts) == 3, f"Expected 3 <script> blocks (marked, data, app), got {len(scripts)}"
            marked_code, data_block, app_code = scripts
            harness = root / "verify_viewer_dom.js"
            section_ids = [
                "x-final", "x-overview", "x-premise", "x-lore", "x-direction",
                "x-media-sources", "x-script", "x-scenes", "x-cast", "x-sets",
                "x-props", "x-animatic", "x-bgm", "x-shots", "x-calls",
            ]
            harness.write_text(
                "const elements = new Map();\n"
                "function makeEl(id) {\n"
                "  return {\n"
                "    id, innerHTML: '', textContent: '', style: {}, dataset: {},\n"
                "    classList: { add(){}, remove(){}, toggle(){}, contains(){ return false; } },\n"
                "    addEventListener(){},\n"
                "    querySelectorAll(){ return []; }\n"
                "  };\n"
                "}\n"
                f"for (const id of {json.dumps([*section_ids, 'modal', 'modal-body', 'data'])}) elements.set(id, makeEl(id));\n"
                f"elements.get('data').textContent = {json.dumps(data_block)};\n"
                "globalThis.document = {\n"
                "  getElementById(id) { if (!elements.has(id)) elements.set(id, makeEl(id)); return elements.get(id); },\n"
                "  querySelectorAll() { return []; }\n"
                "};\n"
                + marked_code + "\n"
                + app_code + "\n"
                + f"for (const id of {json.dumps(section_ids)}) {{\n"
                + "  const html = elements.get(id).innerHTML;\n"
                + "  if (!html || !html.trim()) { throw new Error('Empty rendered section: ' + id); }\n"
                + "}\n"
                + "if (!elements.get('x-final').innerHTML.includes('social_copy.md')) throw new Error('Missing social_copy.md');\n"
                + "if (!elements.get('x-final').innerHTML.includes('quality_report.md')) throw new Error('Missing quality_report.md');\n"
                + "if (elements.get('x-shots').innerHTML.includes('render_shot prompt')) throw new Error('Legacy render_shot label');\n",
                encoding="utf-8",
            )
            proc = sp.run([node_bin, str(harness)], capture_output=True, text=True)
            assert proc.returncode == 0, f"Viewer JS runtime error:\n{proc.stderr}\n{proc.stdout}"


def check_distribution_archive() -> None:
    from distribution import EXECUTABLES
    from native import restore_executables

    manifest = json.loads((ROOT / ".antigravity-plugin/marketplace.json").read_text(encoding="utf-8"))["plugins"][0]
    archive = ROOT / "dist" / f"viral-video-{manifest['version']}.zip"
    assert archive.is_file(), f"Missing archive {archive}"
    with tempfile.TemporaryDirectory() as t:
        out = Path(t).resolve() / "plugin"
        with zipfile.ZipFile(archive) as z:
            z.extractall(out)
        restore_executables(out)
        skill = out / "skills/viral-video"
        assert not (skill / "scripts/spark").exists()
        for rel in EXECUTABLES:
            target = skill / rel
            assert target.is_file(), f"Missing executable {rel}"
            assert os.access(target, os.X_OK), f"Not executable after restore: {rel}"
            assert stat.S_IMODE(target.stat().st_mode) == 0o755
        ws = Path(t).resolve() / "workspace"
        ws.mkdir()
        res = sp.run(
            [skill / "scripts/viral", "probe", "check"],
            cwd=ws,
            env=dict(
                PATH=os.environ["PATH"],
                HOME=str(ws),
                PYTHONPATH=str(Path(__import__("PIL").__file__).parents[1]),
            ),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert res.returncode == 0, (res.stdout, res.stderr)
        info = json.loads(res.stdout)
        from viral_video.core.version import VERSION
        assert info["version"] == manifest["version"] == VERSION


if __name__ == "__main__":
    check_static_architecture()
    check_runtime_regressions()
    check_distribution_archive()
    print(
        "PASS 5-tier strict tree boundaries, zero sibling coupling, zero legacy residue, zero 3rd-party pip deps, "
        "dynamic deps, targeted invalidation, contracts, rework budget, frozen model_id and current archive execution"
    )
