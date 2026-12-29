"""End-to-end regression tests for all 5 architectural optimizations:
1. Precision stage-scoped signatures, compiled_script.md decoupling, and CWD-independent delivery audit.
2. Streamlined gate profile, multi-stage checkpoint batching, and concurrent wave image generation + locked telemetry.
3. Decoupled voice_plan.json / mix_plan.json, native dynamic BGM muting/ducking/fades + EBU R128 loudnorm, and relocate.
4. Usage & reference cost telemetry (`viral <P> cost` and `production_report.json["cost_summary"]`).
5. Sandbox-friendly `VIRAL_PROVIDERS_JSON` and `viral <P> config show | sync-sandbox`.
"""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/viral-video/skills/viral-video"
VIRAL = SKILL / "scripts/viral"
sys.path.insert(0, str(SKILL))

from viral_video import adapters
from viral_video.media import engine
from viral_video.storage import database as db


def _run(args: list[str], *, env: dict[str, str], cwd: Path | None = None, check: bool = True) -> sp.CompletedProcess[str]:
    proc = sp.run(
        [str(VIRAL), *args],
        env=env,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if check and proc.returncode != 0:
        raise AssertionError(f"Command failed ({proc.returncode}): {args}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
    return proc


def _write_json(path: Path, data: object) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _make_png(path: Path, color: tuple[int, int, int] = (40, 120, 200), size: tuple[int, int] = (720, 1280)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def _make_clip(path: Path, dur: float = 2.0, freq: int | None = None, amp: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if freq and amp > 0:
        a_src = f"sine=frequency={freq}:sample_rate=48000:duration={dur},volume={amp}"
    else:
        a_src = f"anullsrc=r=48000:cl=stereo"
    sp.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c=#224466:s=360x640:r=30:d={dur}",
            "-f", "lavfi", "-i", a_src,
            "-t", str(dur),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            str(path),
        ],
        check=True,
    )
    return path


def _make_wav(path: Path, dur: float = 6.0, freq: int = 440, amp: float = 0.5) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sp.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur},volume={amp}",
            "-ac", "2", "-ar", "48000",
            str(path),
        ],
        check=True,
    )
    return path


def _mean_volume_db(video_path: Path, start: float, dur: float) -> float:
    proc = sp.run(
        [
            "ffmpeg", "-v", "info",
            "-ss", f"{start:.3f}", "-t", f"{dur:.3f}",
            "-i", str(video_path),
            "-af", "volumedetect",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    m = re.search(r"mean_volume:\s*(-?[0-9.]+)\s*dB", proc.stderr)
    assert m, f"volumedetect output missing mean_volume:\n{proc.stderr}"
    return float(m.group(1))


def _assess_payload(stage_evidence: str, mode_key: str = "mode.drama", extra_modes: tuple[str, ...] = ()) -> dict:
    ev = {
        "stage": stage_evidence,
        mode_key: f"主模式核验通过：{stage_evidence}（结构与可视化原理清晰）",
        "style.custom": f"风格核验通过：{stage_evidence}（画面影调与家庭真实感统一）",
    }
    for idx, mk in enumerate(extra_modes, 1):
        ev[mk] = f"辅助模式{idx}核验通过：{stage_evidence}（冲突与情绪节拍衔接自然）"
    return {
        "verdict": "PASS",
        "evidence": ev,
        "responses": [],
        "fixes": [],
    }


def test_opt1_signatures_compiled_script_and_cwd_delivery(tmp: Path) -> None:
    proj_dir = tmp / "projects_opt1"
    cfg_dir = tmp / "cfg_opt1"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "VIRAL_PROJECTS_DIR": str(proj_dir),
        "VIRAL_CONFIG_DIR": str(cfg_dir),
        "VIRAL_AUTO_VIEWER": "0",
    }
    env.pop("VIRAL_PROVIDERS_JSON", None)
    p = "opt1-demo"
    _run([p, "scaffold", "episode", "--init"], env=env)
    pdir = proj_dir / p
    ep = pdir / "episode-001"
    (pdir / "initialPrompt.md").write_text("测试儿童语言启蒙科普短片\n", encoding="utf-8")

    # 1. Core creative plan (before elaboration)
    plan_path = _write_json(
        pdir / "creative_plan.json",
        {
            "style_id": "custom",
            "style_brief": "温暖家庭写实风",
            "primary": "educational",
            "secondary": ["drama"],
            "duration": 30,
            "ratio": "9:16",
            "resolution": "720P",
            "dialogue": False,
            "narration": True,
            "subtitles": True,
            "production_mode": "narration",
        },
    )
    sources_path = _write_json(
        pdir / "media_sources.json",
        {
            "topic": "1-3岁儿歌语言启蒙",
            "verified_facts": [{"claim": "留白互动提升词汇习得", "source": "https://example.org/study", "date": "2026-01"}],
        },
    )
    (ep / "research_notes.md").write_text("# 调研记录\n核心研究来源与受众痛点分析已完成，包含三组真实家长反馈。\n", encoding="utf-8")
    (ep / "facts_sheet.md").write_text("# 事实核查表\n全部核心发育里程碑与互动建议均已核对出处。\n", encoding="utf-8")

    # Pass research -> creative -> facts (educational mode DAG order)
    for stg, fpaths, desc in [
        ("research", [sources_path, ep / "research_notes.md"], "核对多源儿科发展资料并保存出处链接"),
        ("creative", [plan_path], "对比三套方案选定互动停顿法，规格30秒9:16 720P清晰可执行"),
        ("facts", [sources_path, ep / "facts_sheet.md"], "逐条核查1-3岁语言发育数据与实操建议"),
    ]:
        ev = _write_json(ep / f"ev_{stg}.json", _assess_payload(desc, mode_key="mode.educational", extra_modes=("mode.drama",)))
        res = json.loads(_run([p, "finish", stg, "--assess", str(ev), *[str(x) for x in fpaths]], env=env).stdout)
        assert res["status"] == "PASS", f"Expected {stg} PASS, got: {res}"

    # 1a. Enriching creative_plan.json elaboration keys must NOT invalidate research or facts
    plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
    plan_data.update(
        {
            "title": "儿歌，别唱完",
            "audience": "1-3岁婴幼儿家长",
            "hook": "唱到最后一字突然停住",
            "emotional_arc": "焦虑->顿悟->安心",
            "shot_count": 3,
            "sound_and_music": "轻柔木琴+人声留白",
        }
    )
    _write_json(plan_path, plan_data)
    res_after_elab = json.loads(_run([p, "resume"], env=env).stdout)
    assert res_after_elab["stages"]["research"]["status"] == "DONE", f"research invalidated by elaboration: {res_after_elab['stages']['research']}"
    assert res_after_elab["stages"]["facts"]["status"] == "DONE", f"facts invalidated by elaboration: {res_after_elab['stages']['facts']}"
    # Re-pass creative after editing its own deliverable (without ever touching research/facts)
    ev_creative2 = _write_json(ep / "ev_creative2.json", _assess_payload("补充标题、钩子与情绪曲线后重新确认创意定稿", "mode.educational", extra_modes=("mode.drama",)))
    assert json.loads(_run([p, "finish", "creative", "--assess", str(ev_creative2), str(plan_path)], env=env).stdout)["status"] == "PASS"

    # 1b. Appending sourcing_decisions / assets to media_sources.json must NOT invalidate research or facts
    src_data = json.loads(sources_path.read_text(encoding="utf-8"))
    src_data["sourcing_decisions"] = [
        {"target": "主角妈妈", "modality": "image", "strategy": "ai_generated", "reason": "虚构家庭演绎角色"}
    ]
    src_data["assets"] = [{"id": "bg-01", "path": str(ep / "dummy.png")}]
    _write_json(sources_path, src_data)
    res_after_src = json.loads(_run([p, "resume"], env=env).stdout)
    assert res_after_src["stages"]["research"]["status"] == "DONE", "research invalidated by sourcing_decisions!"
    assert res_after_src["stages"]["facts"]["status"] == "DONE", "facts invalidated by sourcing_decisions!"

    # Mutating verified_facts MUST still invalidate research & facts
    src_data["verified_facts"].append({"claim": "新核实事实", "source": "https://example.org/new", "date": "2026-02"})
    _write_json(sources_path, src_data)
    res_after_fact_change = json.loads(_run([p, "resume"], env=env).stdout)
    assert res_after_fact_change["stages"]["research"]["status"] == "READY", "research should invalidate on verified_facts edit"
    assert res_after_fact_change["stages"]["facts"]["status"] == "BLOCKED", "facts should block when research invalidates"

    # Restore verified_facts -> both return to DONE without re-running!
    src_data["verified_facts"].pop()
    _write_json(sources_path, src_data)
    res_restored = json.loads(_run([p, "resume"], env=env).stdout)
    assert res_restored["stages"]["research"]["status"] == "DONE"
    assert res_restored["stages"]["facts"]["status"] == "DONE"

    # 1c. Authored script.md must NOT be overwritten by compile (writes compiled_script.md instead)
    authored_script = "# 儿歌，别唱完（精修定稿剧本）\n\n## 第一场\n妈妈轻声唱到一半突然停顿，宝宝接出最后一个词。\n"
    (ep / "script.md").write_text(authored_script, encoding="utf-8")
    _write_json(
        ep / "direction.json",
        {
            "tone_dimensions": {"primary": "温暖纪实", "secondary": "轻喜剧"},
            "director_reference": "是枝裕和自然光室内观察",
            "audiovisual_decisions": {"camera": "手持低机位平视儿童"},
            "imagery_system": {"motifs": [{"name": "停顿的节拍", "meaning": "给孩子留出语言输出窗口", "landings": ["S01-001"]}]},
        },
    )
    ev_script = _write_json(ep / "ev_script.json", _assess_payload("剧本起承转合清晰，旁白与停顿节奏紧密配合", "mode.educational", extra_modes=("mode.drama",)))
    assert json.loads(_run([p, "finish", "script", "--assess", str(ev_script), str(ep / "script.md")], env=env).stdout)["status"] == "PASS"

    # Scaffold cast/set/prop + scene-01 and run compile
    _run([p, "scaffold", "cast", "--name", "mama"], env=env)
    _run([p, "scaffold", "set", "--name", "living-room"], env=env)
    _run([p, "scaffold", "prop", "--name", "picture-book"], env=env)
    _make_png(ep / "cast/mama/front.png", (180, 140, 120))
    _make_png(ep / "movie-set/living-room/establishing.png", (210, 195, 165))
    _make_png(ep / "props/picture-book/hero.png", (100, 160, 190))
    _run([p, "scaffold", "manifests"], env=env)

    (ep / "scenes/scene-01.md").write_text("# Scene 01\n温暖客厅早教互动。\n", encoding="utf-8")
    _write_json(
        ep / "scenes/scene-01.json",
        {
            "scene": {
                "id": "S01",
                "name": "Warm Living Room",
                "description": "Warm sunlit living room morning play",
                "set_id": "living-room",
            },
            "shots": [
                {
                    "id": "S01-001",
                    "scene": "S01",
                    "kind": "r2v",
                    "duration": 5,
                    "role": "narration",
                    "shot_group_role": "建立",
                    "characters": ["mama"],
                    "props": ["picture-book"],
                    "narration_text": "唱儿歌时，试试在最后一个字停下来。",
                    "prompt": "Warm sunlit living room, gentle push in, mother pauses mid-song with expectant smile, clean frame no text",
                    "use_prev_last_frame_as_first": False,
                }
            ],
        },
    )
    # Direct compile via storyboard.compile_scenes (no need to pass every intermediate stage just to test script.md preservation)
    from viral_video.core.context import ProductionContext
    from viral_video.creation import storyboard as sb_mod
    from viral_video.quality import inspection

    ctx = ProductionContext(project=pdir, episode=ep)
    sb_mod.compile_scenes(ctx, mode_name="narration", resolution="720P", ratio="9:16")
    assert (ep / "script.md").read_text(encoding="utf-8") == authored_script, "compile_scenes overwrote authored script.md!"
    assert (ep / "compiled_script.md").is_file(), "compile_scenes did not write compiled_script.md!"
    res_after_compile = json.loads(_run([p, "resume"], env=env).stdout)
    assert res_after_compile["stages"]["script"]["status"] == "DONE", "script stage invalidated after compile_scenes!"

    # 1d. CWD-independent delivery signature check
    deliv_dir = ep / "delivery-v1"
    deliv_dir.mkdir(parents=True, exist_ok=True)
    f_final = _make_clip(deliv_dir / "final.mp4", dur=2.0)
    f_clean = _make_clip(deliv_dir / "final_clean.mp4", dur=2.0)
    other_cwd = tmp / "unrelated_cwd"
    other_cwd.mkdir(parents=True, exist_ok=True)
    prev_cwd = Path.cwd()
    try:
        os.chdir(deliv_dir)
        srcs_in_deliv, _, _ = inspection.sources(ctx, "delivery", [str(f_final), str(f_clean)])
        sig_in_deliv = inspection.signature(ctx, "delivery", [], {}, srcs_in_deliv)
        os.chdir(other_cwd)
        srcs_elsewhere, _, _ = inspection.sources(ctx, "delivery", [str(f_final), str(f_clean)])
        sig_elsewhere = inspection.signature(ctx, "delivery", [], {}, srcs_elsewhere)
    finally:
        os.chdir(prev_cwd)
    assert sig_in_deliv == sig_elsewhere, f"delivery signature changed with CWD!\n{sig_in_deliv}\nvs\n{sig_elsewhere}"


def test_opt2_checkpoint_and_concurrent_images(tmp: Path) -> None:
    proj_dir = tmp / "projects_opt2"
    cfg_dir = tmp / "cfg_opt2"
    cfg_dir.mkdir(parents=True, exist_ok=True)

    # Create a tiny fake image/edit command adapter that writes a valid PNG and sleeps briefly
    fake_adapter = tmp / "fake_img_adapter.py"
    fake_adapter.write_text(
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "from PIL import Image\n"
        "req = json.loads(sys.stdin.read())\n"
        "payload = req['request']\n"
        "time.sleep(0.05)\n"
        "out = Path(payload['directory']) / f\"{payload['name']}.png\"\n"
        "out.parent.mkdir(parents=True, exist_ok=True)\n"
        "refs = payload.get('images') or []\n"
        "for r in refs:\n"
        "    assert Path(r).is_file(), f'missing ref {r}'\n"
        "Image.new('RGB', (360, 640), (60, 140, 210) if not refs else (210, 120, 60)).save(out)\n"
        "print(json.dumps({'ok': True, 'saved': str(out), 'refs_seen': len(refs)}))\n",
        encoding="utf-8",
    )
    providers_inline = {
        "defaults": {"image": "fakeimg", "edit": "fakeimg"},
        "adapters": {
            "fakeimg": {
                "command": [sys.executable, str(fake_adapter)],
                "capabilities": ["image", "edit"],
                "timeout": 30,
            }
        },
    }
    env = {
        **os.environ,
        "VIRAL_PROJECTS_DIR": str(proj_dir),
        "VIRAL_CONFIG_DIR": str(cfg_dir),
        "VIRAL_PROVIDERS_JSON": json.dumps(providers_inline),
        "VIRAL_AUTO_VIEWER": "0",
    }
    p = "opt2-demo"
    _run([p, "scaffold", "episode", "--init"], env=env)
    pdir = proj_dir / p
    ep = pdir / "episode-001"
    (pdir / "initialPrompt.md").write_text("测试精简门禁、批量提交与并发出图\n", encoding="utf-8")
    plan_path = _write_json(
        pdir / "creative_plan.json",
        {
            "style_id": "custom",
            "style_brief": "明快科普风",
            "primary": "educational",
            "secondary": [],
            "duration": 30,
            "ratio": "9:16",
            "resolution": "720P",
            "dialogue": False,
            "narration": True,
            "subtitles": True,
            "production_mode": "narration",
            "gate_profile": "streamlined",
        },
    )
    _write_json(
        pdir / "media_sources.json",
        {"topic": "并发与门禁测试", "verified_facts": [{"claim": "测试事实", "source": "https://example.org", "date": "2026-01"}]},
    )
    (ep / "research_notes.md").write_text("# 调研笔记\n完整来源与受众痛点整理完毕。\n", encoding="utf-8")
    (ep / "facts_sheet.md").write_text("# 事实核对\n所有科学条目均已逐条核验无误。\n", encoding="utf-8")

    # 2a. Pass research first, then verify high-stakes `creative` MUST still require explicit assess even under streamlined profile
    ev_res = _write_json(ep / "ev_research.json", _assess_payload("完成多源检索与真实素材规划", "mode.educational"))
    assert json.loads(_run([p, "finish", "research", "--assess", str(ev_res), str(ep / "research_notes.md")], env=env).stdout)["status"] == "PASS"

    res_creative_no_assess = json.loads(_run([p, "finish", "creative", str(plan_path)], env=env).stdout)
    assert res_creative_no_assess["status"] == "PENDING", f"creative should not auto-pass: {res_creative_no_assess}"

    # 2b. `checkpoint` batch: commit creative (with assessment), facts (missing assessment), and script (with assessment)
    (ep / "script.md").write_text("# 测试剧本\n第一场：妈妈与孩子互动朗读儿歌并留白。\n", encoding="utf-8")
    batch_file = _write_json(
        ep / "batch_checkpoint.json",
        {
            "stages": [
                {
                    "stage": "creative",
                    "files": [str(plan_path)],
                    "assessment": _assess_payload("三方案比较完成并选定明快科普风", "mode.educational"),
                },
                {
                    "stage": "facts",
                    "files": [str(ep / "facts_sheet.md")],
                },
                {
                    "stage": "script",
                    "files": [str(ep / "script.md")],
                    "assessment": _assess_payload("剧本结构清晰，首句切入育儿痛点", "mode.educational"),
                },
            ]
        },
    )
    assert _run([p, "checkpoint", str(batch_file)], env=env, check=False).returncode
    batch = json.loads(batch_file.read_text())
    script_entry = batch["stages"].pop()
    # Pre-validation: if item #2 points to a missing assessment file, item #1 must NOT be half-committed
    bad_batch = _write_json(
        ep / "bad_checkpoint.json",
        {
            "stages": [
                batch["stages"][0],
                {**batch["stages"][1], "assessment": str(ep / "does_not_exist.json")},
            ]
        },
    )
    assert _run([p, "checkpoint", str(bad_batch)], env=env, check=False).returncode != 0
    assert json.loads(_run([p, "resume"], env=env).stdout)["stages"]["creative"]["status"] == "READY"
    assert json.loads(_run([p, "finish", "facts", str(ep / "facts_sheet.md")], env=env).stdout)["status"] == "PENDING"
    batch["stages"][1]["assessment"] = _assess_payload("逐条核验事实来源", "mode.educational")
    for entries in (batch["stages"], [script_entry]):
        _write_json(batch_file, {"stages": entries})
        cp_out = json.loads(_run([p, "checkpoint", str(batch_file)], env=env).stdout)
        assert cp_out["ok"] and [r["status"] for r in cp_out["results"]] == ["PASS"] * len(entries)

    # 2c. Wave-based concurrent `preview image-batch` with `@ref` resolution + concurrent telemetry integrity
    img_out = ep / "batch_imgs"
    img_out.mkdir(parents=True, exist_ok=True)
    img_batch = _write_json(
        ep / "image_batch.json",
        {
            "concurrency": 3,
            "items": [
                {"id": "hero", "mode": "image", "directory": str(img_out), "name": "hero", "prompt": "main character", "size": "9:16"},
                {"id": "room", "mode": "image", "directory": str(img_out), "name": "room", "prompt": "warm living room", "size": "9:16"},
                {"id": "book", "mode": "image", "directory": str(img_out), "name": "book", "prompt": "colorful picture book", "size": "9:16"},
                {
                    "id": "kf1",
                    "mode": "edit",
                    "depends_on": ["hero", "room"],
                    "images": ["@hero", "@room"],
                    "directory": str(img_out),
                    "name": "kf1",
                    "prompt": "hero in room",
                    "size": "9:16",
                },
                {
                    "id": "kf2",
                    "mode": "edit",
                    "depends_on": ["hero", "book"],
                    "images": ["@hero", "@book"],
                    "directory": str(img_out),
                    "name": "kf2",
                    "prompt": "hero holding book",
                    "size": "9:16",
                },
            ],
        },
    )
    batch_res = json.loads(_run([p, "preview", "image-batch", str(img_batch), "--concurrency", "3"], env=env).stdout)
    assert len(batch_res["files"]) == 5 and batch_res["concurrency"] == 3 and len(batch_res["waves"]) == 2
    assert sorted(batch_res["waves"][0]) == ["book", "hero", "room"]
    assert sorted(batch_res["waves"][1]) == ["kf1", "kf2"]
    for iid in ("hero", "room", "book", "kf1", "kf2"):
        assert Path(batch_res["results"][iid]["file"]).is_file()

    # Verify concurrent telemetry writes produced valid, uncorrupted JSONL
    log_path = ep / "logs/model_calls.jsonl"
    assert log_path.is_file()
    lines = [ln for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 5, f"Expected 5 telemetry records, got {len(lines)}"
    parsed_logs = [json.loads(ln) for ln in lines]
    assert all(r["stage"] in ("image", "edit") and r["exit_code"] == 0 for r in parsed_logs), parsed_logs

    # 2d. Also test `storyboard animatic --generate --concurrency 2` concurrent panel generation
    _write_json(
        pdir / "creative_plan.json",
        {
            **json.loads(plan_path.read_text(encoding="utf-8")),
            "allow_empty_assets": True,
            "allow_empty_assets_reason": "test concurrent animatic",
        },
    )
    _write_json(
        pdir / "media_sources.json",
        {
            "topic": "并发与门禁测试",
            "verified_facts": [{"claim": "测试事实", "source": "https://example.org", "date": "2026-01"}],
            "sourcing_decisions": [{"target": "分镜图", "media_type": "image", "strategy": "ai_generated", "reason": "test"}],
        },
    )
    (ep / "scenes/scene-01.md").write_text("# Scene 01\nTwo-shot animatic test.\n", encoding="utf-8")
    _write_json(
        ep / "scenes/scene-01.json",
        {
            "scene": {"id": "S01", "name": "Room", "description": "Test scene"},
            "shots": [
                {"id": "S01-001", "scene": "S01", "kind": "t2v", "duration": 4, "shot_group_role": "建立", "prompt": "Shot one warm room"},
                {"id": "S01-002", "scene": "S01", "kind": "t2v", "duration": 4, "shot_group_role": "递进", "prompt": "Shot two warm room"},
            ],
        },
    )
    _run([p, "compile"], env=env)
    # Build animatic manifest and run concurrent generation directly via orchestrator (skipping intermediate voice/graphics/assets gates)
    anim_manifest = json.loads(_run([p, "storyboard", "animatic"], env=env).stdout)
    assert anim_manifest["panels"] == 2
    from unittest.mock import patch
    from viral_video.application import orchestrator as orch
    from viral_video.core.context import ProductionContext
    old_env = {k: os.environ.get(k) for k in ("VIRAL_PROJECTS_DIR", "VIRAL_CONFIG_DIR", "VIRAL_PROVIDERS_JSON", "VIRAL_AUTO_VIEWER")}
    try:
        os.environ["VIRAL_PROJECTS_DIR"] = str(proj_dir)
        os.environ["VIRAL_CONFIG_DIR"] = str(cfg_dir)
        os.environ["VIRAL_PROVIDERS_JSON"] = json.dumps(providers_inline)
        os.environ["VIRAL_AUTO_VIEWER"] = "0"
        ctx2 = ProductionContext(project=pdir, episode=ep)
        with patch.object(orch.workflow, "require", return_value=None):
            assert orch._run_storyboard_subcommand(ctx2, ["animatic", "--generate", "--concurrency", "2"]) == 0
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    panel_imgs = sorted((ep / "storyboard-panels").glob("*.png"))
    assert len(panel_imgs) == 2, f"Expected 2 generated animatic panels, got {panel_imgs}"
    panels_data = json.loads((ep / "storyboard-panels/panels.json").read_text(encoding="utf-8"))
    assert all(
        (p_item.get("images") and all(Path(img).is_file() for img in p_item["images"]))
        or (p_item.get("image") and Path(p_item["image"]).is_file())
        for p_item in panels_data["panels"]
    ), panels_data["panels"]


def test_opt3_decoupled_voice_mix_dynamic_bgm_loudnorm_and_relocate(tmp: Path) -> None:
    proj_dir = tmp / "projects_opt3"
    cfg_dir = tmp / "cfg_opt3"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "VIRAL_PROJECTS_DIR": str(proj_dir),
        "VIRAL_CONFIG_DIR": str(cfg_dir),
        "VIRAL_AUTO_VIEWER": "0",
    }
    env.pop("VIRAL_PROVIDERS_JSON", None)
    p = "opt3-demo"
    _run([p, "scaffold", "episode", "--init"], env=env)
    pdir = proj_dir / p
    ep = pdir / "episode-001"
    (pdir / "initialPrompt.md").write_text("测试解耦语音混音与动态BGM静音\n", encoding="utf-8")

    # Create 3 real clips (2s each), 1 voice clip, 1 loud sine BGM
    c1 = _make_clip(ep / "clips/S01-001-ver1.mp4", dur=2.0)
    c2 = _make_clip(ep / "clips/S01-002-ver1.mp4", dur=2.0)
    c3 = _make_clip(ep / "clips/S01-003-ver1.mp4", dur=2.0)
    v1 = _make_wav(ep / "voices/v1.wav", dur=1.5, freq=660, amp=0.25)
    bgm = _make_wav(ep / "bgm/theme.wav", dur=7.0, freq=440, amp=0.6)

    # Write decoupled voice_plan.json, pass voice stage signature check, then add mix_plan.json and verify voice signature is UNCHANGED
    vp_path = _write_json(ep / "voice_plan.json", {"voices": {"S01-001": str(v1)}})
    _write_json(
        pdir / "creative_plan.json",
        {
            "style_id": "custom",
            "style_brief": "温暖家庭写实风",
            "primary": "educational",
            "secondary": [],
            "duration": 30,
            "ratio": "9:16",
            "resolution": "720P",
            "dialogue": False,
            "narration": True,
            "subtitles": True,
            "production_mode": "narration",
        },
    )
    from viral_video.core.context import ProductionContext
    from viral_video.quality import inspection as insp_mod

    ctx3 = ProductionContext(project=pdir, episode=ep)
    v_srcs_before, _, _ = insp_mod.sources(ctx3, "voice", [str(vp_path), str(v1)])
    v_sig_before = insp_mod.signature(ctx3, "voice", [], {}, v_srcs_before)

    _write_json(
        ep / "mix_plan.json",
        {
            "bgm": str(bgm),
            "bgm_gain": 0.45,
            "mute_shots": ["S01-002"],
            "mute_fade_s": 0.15,
            "duck_on_speech": True,
            "duck_gain": 0.35,
            "fade_in_s": 0.15,
            "fade_out_s": 0.15,
            "loudnorm": True,
        },
    )
    v_srcs_after, _, _ = insp_mod.sources(ctx3, "voice", [str(vp_path), str(v1)])
    v_sig_after = insp_mod.signature(ctx3, "voice", [], {}, v_srcs_after)
    assert v_sig_before == v_sig_after, "Adding mix_plan.json must NOT invalidate voice stage signature!"

    loaded = engine.load_audio_plan(ep)
    assert loaded["voices"]["S01-001"] == str(v1)
    assert loaded["bgm"] == str(bgm)
    assert loaded["mute_shots"] == ["S01-002"]
    assert loaded["loudnorm"] is True

    # Assemble real master MP4 via FFmpeg with dynamic BGM muting + ducking + loudnorm
    rows = [
        {"id": "S01-001", "scene": 1, "role": "narration", "path": str(c1), "method": "local"},
        {"id": "S01-002", "scene": 1, "role": "action", "path": str(c2), "method": "local"},
        {"id": "S01-003", "scene": 1, "role": "action", "path": str(c3), "method": "local"},
    ]
    out_mp4 = ep / "final/master.mp4"
    engine.assemble(rows, {"width": 360, "height": 640}, loaded, out_mp4, crossfade=0)
    shots_json = out_mp4.with_suffix(".shots.json")
    assert out_mp4.is_file() and shots_json.is_file()
    clock = json.loads(shots_json.read_text(encoding="utf-8"))
    assert len(clock) == 3

    # Verify S01-002 (2.25s..3.75s) is muted dramatically compared to S01-003 (4.25s..5.5s)
    vol_muted = _mean_volume_db(out_mp4, 2.3, 1.3)
    vol_active = _mean_volume_db(out_mp4, 4.3, 1.2)
    assert vol_active - vol_muted >= 25.0, (
        f"Expected muted shot S01-002 to be >=25dB quieter than active S01-003, "
        f"got muted={vol_muted}dB vs active={vol_active}dB"
    )

    # Verify relocate rewrites paths inside BOTH voice_plan.json and mix_plan.json
    old_root = pdir
    new_parent = tmp / "moved_projects_opt3"
    new_parent.mkdir(parents=True, exist_ok=True)
    new_root = new_parent / p
    old_root.rename(new_root)
    rel_env = {**env, "VIRAL_PROJECTS_DIR": str(new_parent)}
    rel_out = json.loads(_run([p, "relocate", str(old_root)], env=rel_env).stdout)
    assert rel_out["updated"] >= 2
    vp_after = json.loads((new_root / "episode-001/voice_plan.json").read_text(encoding="utf-8"))
    mp_after = json.loads((new_root / "episode-001/mix_plan.json").read_text(encoding="utf-8"))
    assert str(new_root) in vp_after["voices"]["S01-001"]
    assert str(new_root) in mp_after["bgm"]


def test_opt4_and_opt5_cost_and_sandbox_config(tmp: Path) -> None:
    proj_dir = tmp / "projects_opt45"
    cfg_dir = tmp / "cfg_opt45"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    _write_json(cfg_dir / "providers.json", {"defaults": {"video": "bailian:happywan", "image": "openai:image"}})
    _write_json(cfg_dir / "preferences.json", {"quality": {"profile": "strict"}})

    base_env = {
        **os.environ,
        "VIRAL_PROJECTS_DIR": str(proj_dir),
        "VIRAL_CONFIG_DIR": str(cfg_dir),
        "VIRAL_AUTO_VIEWER": "0",
    }
    base_env.pop("VIRAL_PROVIDERS_JSON", None)
    p = "opt45-demo"
    _run([p, "scaffold", "episode", "--init"], env=base_env)
    _write_json(
        proj_dir / p / "creative_plan.json",
        {
            "style_id": "custom",
            "style_brief": "纪实写实",
            "primary": "drama",
            "secondary": [],
            "duration": 30,
            "ratio": "9:16",
            "resolution": "720P",
            "dialogue": True,
            "narration": False,
            "subtitles": True,
            "production_mode": "drama",
            "allow_empty_assets": True,
            "allow_empty_assets_reason": "unit test fixture for cost summary",
        },
    )
    _write_json(
        proj_dir / p / "media_sources.json",
        {
            "topic": "成本测试",
            "sourcing_decisions": [{"target": "测试", "media_type": "video", "strategy": "ai_generated", "reason": "test"}],
        },
    )
    ep = proj_dir / p / "episode-001"
    (ep / "scenes/scene-01.md").write_text("# Scene 01\nSunrise window.\n", encoding="utf-8")
    _write_json(
        ep / "scenes/scene-01.json",
        {
            "scene": {"id": "S01", "name": "Room", "description": "Test scene"},
            "shots": [
                {
                    "id": "S01-001",
                    "scene": "S01",
                    "kind": "t2v",
                    "duration": 5,
                    "shot_group_role": "建立",
                    "prompt": "Warm sunrise window, clean frame no text",
                }
            ],
        },
    )
    _run([p, "compile"], env=base_env)
    (ep / "logs").mkdir(parents=True, exist_ok=True)

    # Populate realistic model_calls.jsonl covering text tokens, images, video seconds, TTS chars, plus poll & failed
    records = [
        {
            "ts": "2026-12-28T10:00:00Z",
            "provider": "openai",
            "transport": "openai_cli",
            "stage": "script",
            "kind": "openai_responses_create",
            "model": "gpt-6.3-astra",
            "duration_ms": 4200.0,
            "exit_code": 0,
            "usage": {"input_tokens": 10000, "cached_tokens": 2000, "output_tokens": 2000, "reasoning_tokens": 500, "total_tokens": 12000},
        },
        {
            "ts": "2026-12-28T10:01:00Z",
            "provider": "openai",
            "transport": "openai_cli",
            "stage": "animatic",
            "kind": "openai_image_generate",
            "model": "gpt-image-2.6-sunburst",
            "duration_ms": 18000.0,
            "exit_code": 0,
            "usage": {"images": 1, "size": "1024x1536", "ref_images": 2},
        },
        {
            "ts": "2026-12-28T10:02:00Z",
            "provider": "bailian",
            "transport": "bl_cli",
            "stage": "video",
            "kind": "bl_video_r2v",
            "model": "happywan",
            "duration_ms": 65000.0,
            "exit_code": 0,
            "usage": {"video_seconds": 5, "resolution": "720P", "ref_images": 2},
        },
        {
            "ts": "2026-12-28T10:03:00Z",
            "provider": "bailian",
            "transport": "bl_cli",
            "stage": "speech",
            "kind": "bl_speech_synthesize",
            "model": "cosyvoice-v3.5-flash",
            "duration_ms": 1500.0,
            "exit_code": 0,
            "usage": {"chars": 200},
        },
        # Poll & failed entries must NOT be billed
        {
            "ts": "2026-12-28T10:02:30Z",
            "provider": "bailian",
            "transport": "dashscope_http",
            "stage": "video",
            "kind": "poll_task",
            "model": "happywan",
            "duration_ms": 300.0,
            "exit_code": 0,
        },
        {
            "ts": "2026-12-28T10:04:00Z",
            "provider": "openai",
            "transport": "openai_cli",
            "stage": "animatic",
            "kind": "openai_image_generate",
            "model": "gpt-image-2.6-sunburst",
            "duration_ms": 1000.0,
            "exit_code": 1,
            "error": "rate limit",
            "usage": {"images": 1, "size": "1024x1536"},
        },
    ]
    (ep / "logs/model_calls.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    cost_out = json.loads(_run([p, "cost"], env=base_env).stdout)
    assert cost_out["totals"]["priced_calls"] == 4, f"Expected 4 priced calls: {cost_out}"
    assert cost_out["totals"]["cny"] > 3.0 and cost_out["totals"]["usd"] > 0.4
    assert cost_out["by_model"]["bailian:happywan"]["video_seconds"] == 5.0
    assert cost_out["by_model"]["bailian:cosyvoice-v3.5-flash"]["tts_chars"] == 200
    assert cost_out["by_model"]["openai:gpt-6.3-astra"]["input_tokens"] == 10000
    assert cost_out["by_model"]["openai:gpt-image-2.6-sunburst"]["ok"] == 1
    assert cost_out["by_model"]["openai:gpt-image-2.6-sunburst"]["failed"] == 1

    # Verify status populates production_report.json["cost_summary"] & ["fees"]
    _run([p, "status"], env=base_env)
    report = json.loads((ep / "production_report.json").read_text(encoding="utf-8"))
    assert report["cost_summary"]["totals"]["priced_calls"] == 4
    assert report["fees"]["cny"] == cost_out["totals"]["cny"]

    # Opt 5a: `config show` from file
    cfg_show = json.loads(_run([p, "config", "show"], env=base_env).stdout)
    assert cfg_show["routing"]["global_defaults"]["video"] == "bailian:happywan"
    assert cfg_show["inline_providers_json"] is False

    # Opt 5b: `config sync-sandbox <dest>` copies files with 0600 permissions
    sandbox_dir = tmp / "sandbox_cfg"
    sync_out = json.loads(_run([p, "config", "sync-sandbox", str(sandbox_dir)], env=base_env).stdout)
    assert len(sync_out["copied"]) == 2
    assert (sandbox_dir / "providers.json").is_file() and (sandbox_dir / "preferences.json").is_file()
    mode_bits = stat.S_IMODE((sandbox_dir / "providers.json").stat().st_mode)
    assert mode_bits == 0o600, f"Expected 0600 permissions on synced config, got {oct(mode_bits)}"
    assert "VIRAL_CONFIG_DIR=" in sync_out["export_hint"]

    # Opt 5c: `VIRAL_PROVIDERS_JSON` overrides file cleanly without needing disk file access
    inline_env = {
        **base_env,
        "VIRAL_CONFIG_DIR": str(tmp / "nonexistent_cfg_dir"),
        "VIRAL_PROVIDERS_JSON": json.dumps({"defaults": {"video": "arkcli:video_fast", "script": "openai:gpt-6.2-sol"}}),
    }
    cfg_inline = json.loads(_run([p, "config", "show"], env=inline_env).stdout)
    assert cfg_inline["inline_providers_json"] is True
    assert cfg_inline["routing"]["global_defaults"]["video"] == "arkcli:video_fast"
    assert cfg_inline["routing"]["global_defaults"]["script"] == "openai:gpt-6.2-sol"

    # Opt 5d: Invalid `VIRAL_PROVIDERS_JSON` fails loudly
    bad_env = {**base_env, "VIRAL_PROVIDERS_JSON": "{not-valid-json"}
    bad_proc = _run([p, "config", "show"], env=bad_env, check=False)
    assert bad_proc.returncode != 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        tmp_path = Path(td).resolve()
        test_opt1_signatures_compiled_script_and_cwd_delivery(tmp_path)
        test_opt2_checkpoint_and_concurrent_images(tmp_path)
        test_opt3_decoupled_voice_mix_dynamic_bgm_loudnorm_and_relocate(tmp_path)
        test_opt4_and_opt5_cost_and_sandbox_config(tmp_path)
    print(
        "PASS 5 architecture optimizations: scoped signatures/compiled_script/CWD delivery, "
        "checkpoint/concurrent image-batch, decoupled voice+mix/dynamic BGM/loudnorm/relocate, "
        "usage cost reporting, and VIRAL_PROVIDERS_JSON/config sync-sandbox"
    )
