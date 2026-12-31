"""Regression suite for the 6-Family World-Model Physical Reality Engine, Visual Probes, Gates, and Evolution Flywheel."""
from __future__ import annotations

import json
import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
V = Path(os.getenv("TEST_VIRAL_DIR", ROOT / "plugins/viral-video/skills/viral-video"))
sys.path.insert(0, str(V))

from viral_video.adapters import review as review_adapter
from viral_video.creation import prompts, storyboard as sb_mod
from viral_video.domain import physics
from viral_video.quality import asset_check
from viral_video.storage import physics_store


EXPECTED_SIX_FAMILIES = {
    "frame_transform",
    "affordance_mechanics",
    "gravity_support_fluid",
    "rigid_kinematics",
    "optics_field",
    "state_conservation",
}


def test_physics_registry_schema_and_all_six_families() -> None:
    rules_raw = json.loads((V / "config/physics_rules.json").read_text(encoding="utf-8"))
    validated = physics.validate_rules_registry(rules_raw)
    assert set(validated["families"].keys()) == EXPECTED_SIX_FAMILIES
    total_cases = sum(len(f["failure_archetypes"]) for f in validated["families"].values())
    assert total_cases >= 8, f"Expected >= 8 seeded failure archetypes, got {total_cases}"

    # 1. frame_transform + affordance_mechanics + rigid_kinematics (ambiguous authoring triggers lint warnings)
    bad_keyboard_shot = {
        "id": "S01-004",
        "scene": "S01",
        "characters": ["吕芳"],
        "props": ["双层红色合成器键盘-舞台态"],
        "prompt": "中景，吕芳站在双层红色键盘后方高速弹奏，眼神望向画右。",
        "animatic_prompt": "中景，吕芳站在双层红色合成器键盘后，眉头紧锁。",
    }
    p_bad = physics.profile_shot(bad_keyboard_shot, rules=validated, has_scene_set=True)
    assert {"frame_transform", "affordance_mechanics", "rigid_kinematics"}.issubset(p_bad["active_invariants"]), p_bad
    assert p_bad["observation_plan"]["animatic_resolution"] == "high_1to1_crop"
    assert p_bad["observation_plan"]["video_min_fps"] == 3
    warns = p_bad["contract_warnings"]
    assert any("180-degree 2D reference inversion" in w for w in warns), warns
    assert any("effector->functional-surface" in w for w in warns), warns
    assert any("combines location set reference" in w for w in warns), warns

    # Explicit prose orientation + contact clears authoring warnings
    good_keyboard_shot = {
        "id": "S01-004",
        "scene": "S01",
        "characters": ["吕芳"],
        "props": ["双层红色合成器键盘-舞台态"],
        "prompt": "斜侧微俯3/4中景，双层红键盘黑白琴键朝向吕芳身前，红色背板在远端外侧，吕芳十指准确按压在黑白琴键上弹奏。",
        "animatic_prompt": "3/4中景，黑白琴键朝向吕芳本人、红色背壳在远端外侧，吕芳双手手指按在黑白琴键上。",
    }
    assert physics.lint_shot_prop_physics(good_keyboard_shot, has_scene_set=False, rules=validated) == []

    # Structured Shot.physics contract also satisfies authoring contract and validates cleanly
    valid_spec = physics.validate_shot_spec(
        {
            "invariants": ["frame_transform", "affordance_mechanics", "state_conservation"],
            "strict": True,
            "viewpoint_transform": "reorient_to_actor",
            "interactions": [
                {
                    "actor": "吕芳",
                    "effector": "双手十指",
                    "object": "双层红键盘",
                    "active_surface": "上下排黑白琴键",
                    "forbidden_surface": "红色金属背板与装饰旋钮",
                }
            ],
            "conservation": ["全场仅有一台红色双层合成器键盘"],
        },
        "S01-004",
        known_families=validated["families"],
    )
    assert valid_spec["strict"] is True
    for bad_spec in (
        {"invariants": ["unknown_family"]},
        {"viewpoint_transform": "upside_down"},
        {"interactions": [{"actor": "吕芳"}]},
        {"extra_key": 1},
    ):
        try:
            physics.validate_shot_spec(bad_spec, "S01-999", known_families=validated["families"])
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for invalid Shot.physics spec: {bad_spec}")

    # 2. Multi-shot storyboard profiling covering gravity_support_fluid, optics_field, and state_conservation
    multi_shots = [
        bad_keyboard_shot,
        {
            "id": "S01-005",
            "scene": "S01",
            "characters": ["嘉靖"],
            "props": ["青花茶壶", "立式麦克风"],
            "prompt": "近景，嘉靖提起青花茶壶向茶杯倒茶，广袖随起风与舞台烟雾飘动，铜镜映出侧影。",
            "animatic_prompt": "近景，嘉靖提壶倒茶，铜镜反光。",
            "use_prev_last_frame_as_first": False,
        },
        {
            "id": "S01-006",
            "scene": "S01",
            "characters": ["海瑞", "严嵩"],
            "props": ["立式麦克风"],
            "prompt": "中景，海瑞上前一把推开严嵩并拔出立式麦克风高举。",
            "animatic_prompt": "中景，海瑞与严嵩争夺立式麦克风。",
            "use_prev_last_frame_as_first": True,
        },
    ]
    sb_prof = physics.profile_storyboard(
        multi_shots,
        scenes=[{"id": "S01", "set_id": "丹陛舞台"}],
        rules=validated,
    )
    assert sb_prof["needs_world_physics_gate"] is True
    assert set(sb_prof["active_families"].keys()) == EXPECTED_SIX_FAMILIES, sb_prof["active_families"]
    s6_trigs = sb_prof["shots"][2]["triggers"]["state_conservation"]
    assert "structural:chain_continuity" in s6_trigs
    assert "structural:shared_prop_across_shots" in s6_trigs
    assert "structural:multi_actor_interaction" in s6_trigs

    # Pure empty prop/scenery shot with no actor interaction should not emit false actor-orientation authoring warnings
    empty_shot = {"id": "S01-001", "characters": [], "props": ["双层红色合成器键盘-舞台态"], "prompt": "空镜红键盘静置"}
    assert physics.lint_shot_prop_physics(empty_shot, has_scene_set=True, rules=validated) == []

    # Asset frontmatter parsers (prop.md + set.md)
    prop_md = (
        "---\n"
        'name: "双层红色合成器键盘-舞台态"\n'
        'reference_viewpoint: "正面斜45度目录视角"\n'
        'interaction_surface: "黑白琴键朝向演奏者"\n'
        'back_surface: "纯红平整背板朝向观众"\n'
        'rigid_parts: "红色金属琴框与X型支架"\n'
        "---\n# 键盘\n"
    )
    parsed_prop = physics.parse_asset_physics_frontmatter(prop_md)
    prop_note = physics.format_prop_orientation_note(parsed_prop)
    assert "黑白琴键朝向演奏者" in prop_note and "纯红平整背板朝向观众" in prop_note and "红色金属琴框" in prop_note

    set_md = "---\nname: 丹陛舞台\nembedded_objects: 右侧预置红键盘与中央立式麦架\n---\n"
    set_note = physics.format_set_physics_note(physics.parse_asset_physics_frontmatter(set_md))
    assert "右侧预置红键盘与中央立式麦架" in set_note and "3D physical reality" in set_note


def test_prompts_animatic_and_vlm_inject_world_physics_contracts() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve()
        proj = base / "projects" / "band"
        ep = proj / "episode-001"
        (ep / "scenes").mkdir(parents=True)
        (proj / "cast" / "吕芳").mkdir(parents=True)
        (proj / "movie-set" / "舞台").mkdir(parents=True)
        (proj / "props" / "红键盘").mkdir(parents=True)
        (proj / "cast" / "吕芳" / "ref.png").write_bytes(b"PNG")
        (proj / "movie-set" / "舞台" / "set.png").write_bytes(b"PNG")
        (proj / "movie-set" / "舞台" / "set.md").write_text(
            "---\nname: 舞台\nembedded_objects: 右侧预烘焙正面红键盘\n---\n",
            encoding="utf-8",
        )
        (proj / "props" / "红键盘" / "prop.png").write_bytes(b"PNG")
        (proj / "props" / "红键盘" / "prop.md").write_text(
            "---\nname: 红键盘\ninteraction_surface: 黑白琴键朝向演奏者\nback_surface: 纯红背板朝向观众\nrigid_parts: 金属立架\n---\n",
            encoding="utf-8",
        )
        (ep / "cast.json").write_text(json.dumps({"吕芳": {"name": "吕芳", "images": [str(proj / "cast/吕芳/ref.png")]}}), encoding="utf-8")
        (ep / "movie_set.json").write_text(json.dumps({"舞台": {"name": "舞台", "images": [str(proj / "movie-set/舞台/set.png")]}}), encoding="utf-8")
        (ep / "props.json").write_text(
            json.dumps({"红键盘": {"name": "红键盘", "images": [str(proj / "props/红键盘/prop.png")], "md_path": str(proj / "props/红键盘/prop.md")}}),
            encoding="utf-8",
        )

        phys_contract = {
            "invariants": ["frame_transform", "affordance_mechanics", "state_conservation"],
            "strict": True,
            "viewpoint_transform": "reorient_to_actor",
            "interactions": [
                {
                    "actor": "吕芳",
                    "effector": "双手十指",
                    "object": "红键盘",
                    "active_surface": "黑白琴键键面",
                    "forbidden_surface": "红色背壳与旋钮",
                }
            ],
            "conservation": ["舞台上仅有一台红键盘"],
        }
        sb_dict = {
            "title": "band",
            "scenes": [{"id": "S01", "name": "舞台", "description": "舞台", "set_id": "舞台", "characters_present": ["吕芳"], "props_present": ["红键盘"]}],
            "shots": [
                {
                    "id": "S01-001",
                    "scene": "S01",
                    "duration": 4,
                    "kind": "r2v",
                    "role": "drama",
                    "prompt": "中景，吕芳站在红键盘后弹奏。",
                    "animatic_prompt": "中景，吕芳在红键盘后。",
                    "characters": ["吕芳"],
                    "props": ["红键盘"],
                    "physics": phys_contract,
                    "use_prev_last_frame_as_first": False,
                }
            ],
        }
        (ep / "storyboard.json").write_text(json.dumps(sb_dict, ensure_ascii=False), encoding="utf-8")

        from viral_video.domain.storyboard import Storyboard

        sb = Storyboard.model_validate(sb_dict)
        assert sb.shots[0].physics["strict"] is True

        # Animatic reference map injects 2D-to-3D decoupling + asset frontmatter priors
        refs = sb_mod._animatic_reference_entries(ep, sb, sb.shots)
        loc_ref = next(r for r in refs if r["kind"] == "location")
        prop_ref = next(r for r in refs if r["kind"] == "prop")
        assert "右侧预烘焙正面红键盘" in loc_ref["instruction"]
        assert "obey 3D physical reality" in loc_ref["instruction"]
        assert "canonical appearance/material prior, NEVER as a 2D screen-space sticker angle" in prop_ref["instruction"]
        assert "黑白琴键朝向演奏者" in prop_ref["instruction"]
        assert "纯红背板朝向观众" in prop_ref["instruction"]

        # Continuity prompt covers all 6 physical invariant families
        cont = sb_mod.build_continuity_prompt(sb, ep)
        assert "8. 物理世界规律与三维空间一致性矛盾（六大不变量：" in cont

        # Video prompt assembly includes Physical reality contract + reference priors
        prepared = prompts.prepare(
            ep,
            {
                "id": "S01-001",
                "prompt": sb_dict["shots"][0]["prompt"],
                "duration": 4,
                "media": [
                    str(proj / "cast/吕芳/ref.png"),
                    str(proj / "movie-set/舞台/set.png"),
                    str(proj / "props/红键盘/prop.png"),
                ],
                "predecessor": None,
                "characters": ["吕芳"],
                "entries": [],
                "audios": [],
                "sync_audio": None,
            },
            "media",
        )
        assert "Physical reality -" in prepared
        assert "Physical contact: 吕芳 [双手十指] -> 红键盘 [黑白琴键键面] (NEVER touch 红色背壳与旋钮)." in prepared
        assert "State conservation: 舞台上仅有一台红键盘." in prepared
        assert "[frame_transform]" in prepared and "[affordance_mechanics]" in prepared
        assert "黑白琴键朝向演奏者" in prepared and "右侧预烘焙正面红键盘" in prepared

        # External VLM review message includes Expected props, 6 invariants, and explicit Shot.physics contract
        msg = review_adapter._build_message(
            shot_id="S01-001",
            characters=["吕芳"],
            prompt=sb_dict["shots"][0]["prompt"],
            duration=4,
            thr=7.0,
            props=["红键盘"],
            physics_spec=phys_contract,
            checks=physics.build_plan(sb_dict, physics.BUILTIN_BASELINE_RULES)["shots"]["S01-001"]["checks"],
        )
        assert "Expected props: 红键盘" in msg
        assert "[frame_transform]" in msg and "physics_violations" in msg
        assert "Explicit shot.physics contract:" in msg


def test_cli_gates_visual_probes_strict_sha_binding_and_evolution_flywheel() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td).resolve()
        proj = base / "projects" / "worldphys"
        ep = proj / "episode-001"
        (ep / "scenes").mkdir(parents=True)
        (proj / "cast" / "吕芳").mkdir(parents=True)
        (proj / "movie-set" / "舞台").mkdir(parents=True)
        (proj / "props" / "双层红键盘").mkdir(parents=True)

        Image.new("RGB", (180, 320), (160, 40, 40)).save(proj / "cast/吕芳/ref.png")
        (proj / "cast/吕芳/cast.md").write_text("---\nname: 吕芳\n---\n", encoding="utf-8")
        Image.new("RGB", (180, 320), (40, 30, 60)).save(proj / "movie-set/舞台/set.png")
        (proj / "movie-set/舞台/set.md").write_text("---\nname: 舞台\n---\n", encoding="utf-8")
        Image.new("RGB", (180, 320), (210, 30, 30)).save(proj / "props/双层红键盘/prop.png")
        # Deliberately omit orientation metadata in prop.md to verify asset_check warning
        (proj / "props/双层红键盘/prop.md").write_text("---\nname: 双层红键盘\n---\n红色合成器键盘\n", encoding="utf-8")

        (proj / "lore.md").write_text("# 舞台乐队\n", encoding="utf-8")
        (proj / "creative_plan.json").write_text(
            json.dumps(
                {
                    "title": "worldphys",
                    "primary": "drama",
                    "secondary": [],
                    "duration": 4,
                    "ratio": "9:16",
                    "resolution": "720P",
                    "dialogue": False,
                    "narration": False,
                    "subtitles": False,
                    "production_mode": "drama",
                }
            ),
            encoding="utf-8",
        )
        raw_clip = base / "raw_clip.mp4"
        sp.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=360x640:rate=30:duration=2.0",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:cl=stereo",
                "-shortest",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(raw_clip),
            ],
            check=True,
        )
        (proj / "media_sources.json").write_text(
            json.dumps(
                {
                    "sourcing_decisions": [
                        {
                            "target": "props/双层红键盘",
                            "media_type": "image",
                            "strategy": "ai_generated",
                            "reason": "test fixture",
                        },
                        {
                            "target": "S01-002",
                            "media_type": "video",
                            "strategy": "user_attachment",
                            "reason": "synthetic strict physics clip",
                            "local_path": str(raw_clip),
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )

        (ep / "scenes/scene-01.md").write_text("# S01 舞台\n吕芳弹键盘与皮影戏试演。\n", encoding="utf-8")
        (ep / "scenes/scene-01.json").write_text(
            json.dumps(
                {
                    "scene": {
                        "id": "S01",
                        "name": "舞台",
                        "description": "舞台",
                        "set_id": "舞台",
                        "characters_present": ["吕芳"],
                        "props_present": ["双层红键盘"],
                    },
                    "shots": [
                        {
                            "id": "S01-001",
                            "scene": "S01",
                            "duration": 2,
                            "kind": "r2v",
                            "role": "drama",
                            "prompt": "中景，吕芳站在双层红键盘后演奏。",
                            "animatic_prompt": "中景，吕芳站在双层红键盘后。",
                            "characters": ["吕芳"],
                            "props": ["双层红键盘"],
                            "use_prev_last_frame_as_first": False,
                        },
                        {
                            "id": "S01-002",
                            "scene": "S01",
                            "duration": 2,
                            "kind": "r2v",
                            "role": "drama",
                            "prompt": "近景，吕芳站在皮影戏纱幕前双手十指按压黑白琴键弹奏，黑白琴键朝向吕芳身前、红色背板朝向观众。",
                            "animatic_prompt": "近景，黑白琴键朝向吕芳本人、红背板朝外，吕芳十指按在琴键上。",
                            "characters": ["吕芳"],
                            "props": ["双层红键盘"],
                            "physics": {
                                "strict": True,
                                "viewpoint_transform": "reorient_to_actor",
                                "interactions": [
                                    {
                                        "actor": "吕芳",
                                        "effector": "双手十指",
                                        "object": "双层红键盘",
                                        "active_surface": "黑白琴键",
                                        "forbidden_surface": "红色背板",
                                    }
                                ],
                            },
                            "use_prev_last_frame_as_first": False,
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (ep / "production_plan.json").write_text(
            json.dumps({"routes": {"S01-001": "video", "S01-002": "user_clip"}}),
            encoding="utf-8",
        )
        (ep / "script.md").write_text("# script\n吕芳弹键盘\n", encoding="utf-8")
        (ep / "voice_plan.json").write_text(json.dumps({"voices": {}}), encoding="utf-8")
        (ep / "mix_plan.json").write_text(json.dumps({"effects": []}), encoding="utf-8")

        conf = base / ".config" / "viral-video"
        conf.mkdir(parents=True)
        (conf / "providers.json").write_text(json.dumps({"defaults": {"video": "happywan", "review": "agent"}}), encoding="utf-8")
        env = dict(
            os.environ,
            HOME=str(base),
            VIRAL_PROJECTS_DIR=str(base / "projects"),
            VIRAL_CONFIG_DIR=str(conf),
            PYTHONPATH=str(Path(__import__("PIL").__file__).parents[1]),
        )

        def run_cli(*args: str, fail: bool = False) -> str:
            r = sp.run([str(V / "scripts/viral"), "worldphys", *args], cwd=base, env=env, capture_output=True, text=True, timeout=60)
            assert bool(r.returncode) == fail, (args, r.stdout, r.stderr)
            return r.stderr if fail else r.stdout

        run_cli("scaffold", "manifests")
        _, notes, _ = asset_check.check_project(proj, episode="episode-001", stage="compile")
        assert any("interaction_surface" in n and "双层红键盘" in n for n in notes), notes

        # `physics rules` and pre-compile `physics profile`
        rules_info = json.loads(run_cli("physics", "rules"))
        assert rules_info["family_count"] == 6 and rules_info["total_archetypes"] >= 8
        prof_before = json.loads(run_cli("physics", "profile", "--shot", "S01-002"))
        assert "optics_field" not in prof_before["shots"][0]["active_invariants"]

        # Sustainable Evolution Flywheel: record a new post-mortem failure archetype + regex trigger (`皮影戏`)
        rec_out = json.loads(
            run_cli(
                "physics",
                "record-case",
                "--family",
                "optics_field",
                "--id",
                "shadow_puppet_screen_inversion",
                "--symptom",
                "皮影戏纱幕投射剪影与真人手部动作左右相反",
                "--root-cause",
                "生图模型将纱幕剪影当作独立正面人物先验绘制，忽略透射光几何",
                "--prevention",
                "明示背光位置与透射投影方向，核验剪影与角色姿态同向",
                "--trigger",
                "皮影戏|纱幕",
            )
        )
        assert rec_out["scope"] == "project" and rec_out["total_archetypes"] == rules_info["total_archetypes"] + 1
        assert (proj / "physics_rules.json").is_file()

        prof_after = json.loads(run_cli("physics", "profile", "--shot", "S01-002"))
        assert "optics_field" in prof_after["shots"][0]["active_invariants"], prof_after
        assert any("皮影戏" in t for t in prof_after["shots"][0]["triggers"]["optics_field"])

        def pass_stage(stage: str, *files: Path) -> dict:
            t = json.loads(run_cli("finish", stage, *map(str, files)))
            assert t["status"] == "PENDING", t
            ev = {k: f"Verified concrete {stage} criterion {k}" for k in t["criteria"]}
            resps = [f"Addressed warning #{i + 1}: {w[:45]}" for i, w in enumerate(t.get("warnings") or [])]
            p_res = base / f"assess_{stage}.json"
            p_res.write_text(json.dumps({"id": t["id"], "verdict": "PASS", "evidence": ev, "responses": resps}), encoding="utf-8")
            done = json.loads(run_cli("assess", stage, str(p_res)))
            assert done["status"] == "PASS", done
            return t

        pass_stage("creative", proj / "creative_plan.json")
        pass_stage("script", ep / "script.md")
        pass_stage("character", ep / "cast.json")
        pass_stage("scene", ep / "movie_set.json")
        pass_stage("prop", ep / "props.json")
        pass_stage("voice", ep / "voice_plan.json")
        pass_stage("sound", ep / "mix_plan.json")
        pass_stage("storyboard", ep / "scenes/scene-01.json", ep / "scenes/scene-01.md")

        (conf / "physics_rules.json").write_text(json.dumps({"families": {"frame_transform": {"video_min_fps": 5}}}))
        run_cli("compile")
        compiled_plan = json.loads((ep / "physics_plan.json").read_text())
        assert compiled_plan["shots"]["S01-002"]["observation_plan"]["video_min_fps"] == 5
        t_comp = pass_stage("compile", ep / "storyboard.json", ep / "continuity.json")
        assert any("S01-001 [frame_transform]" in w for w in t_comp["warnings"]), t_comp["warnings"]
        assert any("combines location set reference" in w for w in t_comp["warnings"]), t_comp["warnings"]

        # Create real animatic panel PNG for S01-001, run `physics probe`, and verify 2x detail crop geometry
        run_cli("storyboard", "animatic")
        panel1 = ep / "storyboard-panels" / "S01-001.png"
        Image.new("RGB", (360, 640), (90, 20, 30)).save(panel1)
        run_cli("storyboard", "animatic")
        probe_anim = json.loads(run_cli("physics", "probe", "--shot", "S01-001"))
        assert probe_anim["probed"] == 1
        anim_probe_png = Path(probe_anim["reports"][0]["animatic_probe"])
        assert anim_probe_png.is_file()
        with Image.open(anim_probe_png) as ap_im:
            assert ap_im.size == (360 * 2 + 12, 640), ap_im.size

        run_cli("storyboard", "animatic", "--confirm")
        t_anim = pass_stage("animatic", panel1)
        assert "world_physics" in t_anim["criteria"], t_anim["criteria"]
        assert any("world_physics:" in w and "S01-001" in w for w in t_anim["warnings"]), t_anim["warnings"]

        # Switch S01-001 to user_clip as well so we can test strict `review` SHA-bound physics probe enforcement end-to-end
        (ep / "production_plan.json").write_text(
            json.dumps({"routes": {"S01-001": "user_clip", "S01-002": "user_clip"}}),
            encoding="utf-8",
        )
        run_cli("compile")
        pass_stage("compile", ep / "storyboard.json", ep / "continuity.json")
        pass_stage("animatic", panel1)

        for sid in ("S01-001", "S01-002"):
            out_mp4 = ep / "clips" / f"{sid}-ver1.mp4"
            run_cli(
                "media",
                "video",
                str(raw_clip),
                str(out_mp4),
                "--mode",
                "clip",
                "--plan",
                str(proj / "creative_plan.json"),
                "--duration",
                "2",
                "--register-shot",
                sid,
                "--episode-dir",
                str(ep),
            )
            run_cli("review", sid, "1", "9.0", f"Verified {sid} clip framing and motion")

        render_note = ep / "render_summary.md"
        render_note.write_text("# Render summary\nAll 2 clips registered and verified.\n", encoding="utf-8")
        pass_stage("render", render_note)

        review_note = ep / "review_summary.md"
        review_note.write_text("# Review summary\nInspected S01-001 and S01-002 across 6 axes and 5-phase physics strips.\n", encoding="utf-8")

        # 1. `finish review` MUST block (`REWORK`) on strict shot S01-002 before `physics probe` is run!
        t_rev_missing_probe = json.loads(run_cli("finish", "review", review_note))
        assert t_rev_missing_probe["status"] == "REWORK", t_rev_missing_probe
        assert any("physics probe --shot S01-002" in i for i in t_rev_missing_probe["issues"]), t_rev_missing_probe["issues"]

        # 2. Run `physics probe --shot S01-002` -> creates 5-phase native-res contact strip
        probe_vid = json.loads(run_cli("physics", "probe", "--shot", "S01-002"))
        rep2 = probe_vid["reports"][0]
        samples = rep2["samples"]
        assert samples["fps"] == 5 and samples["frames"] >= 10
        preview = ep / "physics_reports" / samples["file"]
        assert preview.is_file()
        vid_probe_png = Path(rep2["video_probe"])
        assert vid_probe_png.is_file()
        with Image.open(vid_probe_png) as vp_im:
            fw, fh = rep2["video_meta"]["frame_width"], rep2["video_meta"]["frame_height"]
            assert vp_im.size == (5 * fw + 4 * 8, fh + 30), vp_im.size

        # 3. `finish review` rejects duplicate/lazy observations across active invariants in `.assessment.json`
        ass_path = ep / "physics_reports" / "S01-002.assessment.json"
        ass_path.write_text(
            json.dumps(
                {
                    "probe_sha256": rep2["video_probe_sha256"],
                    "evidence_sha256": rep2["evidence_sha256"],
                    "verdict": "PASS",
                    "observations": {k: "全部物理指标正常无误" for k in rep2["required_fields"]},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        t_rev_dup = json.loads(run_cli("finish", "review", review_note))
        assert t_rev_dup["status"] == "REWORK", t_rev_dup
        assert any("distinct observations" in i for i in t_rev_dup["issues"]), t_rev_dup["issues"]

        # 4. Write distinct SHA-bound per-invariant observations -> `review` gate opens `PENDING` with `world_physics` and passes!
        distinct_obs = {
            inv: f"五相条带 P1-P5 逐帧核验 {inv}：三维朝向、接触点、透射光影与唯一实体均完全符合真实物理定律"
            for inv in rep2["required_fields"]
        }
        ass_path.write_text(
            json.dumps(
                {
                    "probe_sha256": rep2["video_probe_sha256"],
                    "evidence_sha256": rep2["evidence_sha256"],
                    "verdict": "PASS",
                    "observations": distinct_obs,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        saved = preview.read_bytes()
        preview.write_bytes(saved + b"tamper")
        strict_shot = json.loads((ep / "storyboard.json").read_text())["shots"][1]
        issues = physics_store.strict_review_issues(ep, strict_shot, out_mp4, compiled_plan["shots"]["S01-002"])
        assert any("stale physics samples" in i for i in issues), issues
        preview.write_bytes(saved)
        t_rev_ok = pass_stage("review", review_note)
        assert "world_physics" in t_rev_ok["criteria"], t_rev_ok["criteria"]
        (conf / "physics_rules.json").write_text(json.dumps({"families": {"frame_transform": {"video_min_fps": 6}}}))
        assert "physics plan" in run_cli("status", fail=True)
        run_cli("compile")
        changed = json.loads(run_cli("finish", "review", review_note))
        assert changed["status"] == "REWORK" and any("stale physics evidence" in i for i in changed["issues"]), changed


def test_plan_consistency_and_evidence_binding() -> None:
    from unittest.mock import patch
    from viral_video.media import physics_probe

    rules = physics.BUILTIN_BASELINE_RULES
    strict = {"id": "A", "props": ["道具甲"], "physics": {"strict": True}}
    try:
        physics.build_plan({"shots": [strict]}, rules)
    except ValueError as exc:
        assert "at least one active invariant" in str(exc)
    else:
        raise AssertionError("An empty strict contract must fail before rendering")

    sb = {"shots": [strict, {"id": "B", "props": ["道具甲"]}, {"id": "C"}]}
    plan = physics.build_plan(sb, rules)
    profile = plan["shots"]["A"]
    assert profile["active_invariants"] == ["state_conservation"]
    assert "state_conservation" in profile["guardrails"]
    assert physics.plan_warnings(profile, "review")
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, VIRAL_CONFIG_DIR=td):
        ep = Path(td) / "project/episode-001"
        (ep / "clips").mkdir(parents=True)
        (ep / "storyboard.json").write_text(json.dumps(sb))
        physics_store.record_plan(ep, sb)
        assert "[state_conservation]" in prompts._physics_guardrails(ep, "A")
        original = physics_store.current_plan(ep)
        physics_store.record_failure_case(ep.parent, family="state_conservation", case_id="shared",
                                          symptom="object cloned", root_cause="duplicated reference",
                                          prevention="retain a single instance")
        assert physics_store.current_plan(ep) == original
        overlay = Path(td) / "physics_rules.json"
        def override(**fields):
            overlay.write_text(json.dumps({"families": {"state_conservation": fields}}))
            return physics_store.current_plan(ep)["shots"]
        updated = override(video_check="verify one instance after handoff")
        assert updated["A"]["inspection_hash"] != original["shots"]["A"]["inspection_hash"]
        assert updated["A"]["generation_hash"] == original["shots"]["A"]["generation_hash"]
        assert updated["C"] == original["shots"]["C"]
        changed = override(prompt_guardrail="keep one instance throughout the scene")
        assert changed["A"]["generation_hash"] != updated["A"]["generation_hash"]
        assert changed["C"] == updated["C"]

        # Explicit video routing must take precedence over a previously registered local clip.
        native = ep / "clips/A.mp4"
        native.touch()
        local = ep / "clips/A-ver10.mp4"
        local.touch()
        (ep / "production_plan.json").write_text(json.dumps({"routes": {"A": "video"}}))
        with patch.object(physics_probe.ledger, "artifacts", return_value={"A": [{"path": str(local)}]}):
            assert physics_probe._locate_shot_video(ep, "A") == native
            native.unlink()
            (ep / "clips/A-ver9.mp4").touch()
            assert physics_probe._locate_shot_video(ep, "A") == local

    samples = {"fps": 3, "frames": 6, "sha256": "sample-digest"}
    def report(prof, video):
        return dict(shot="A", video_sha256=video, video_probe_sha256="same-strip", samples=samples,
                    invariants=prof["active_invariants"], required_fields=prof["active_invariants"],
                    inspection_hash=prof["inspection_hash"],
                    evidence_sha256=physics.evidence_digest(prof, video, "same-strip", samples))
    old = report(profile, "v1")
    assessment = dict(verdict="PASS", probe_sha256="same-strip", evidence_sha256=old["evidence_sha256"],
                      observations={"state_conservation": "one visible item throughout"})
    def issues(rep, prof=profile, video="v1", verdict=assessment):
        return physics.validate_physics_assessment("A", rep, verdict, profile=prof,
                                                   video_sha256=video, probe_sha256="same-strip")
    assert not issues(old)
    assert issues(dict(old, required_fields=[]))
    assert issues(old, verdict=dict(assessment, evidence_sha256=None))
    assert issues(report(profile, "v2"), video="v2")  # same stills, different source
    assert issues(old, dict(profile, active_invariants=[]), verdict=dict(assessment, observations={}))
    strict["physics"]["conservation"] = ["single prop"]
    revised = physics.build_plan(sb, rules)["shots"]["A"]
    assert issues(old, revised) and issues(report(revised, "v1"), revised)
    extra = physics.merge_rules(rules, {"families": {"state_conservation": {"video_check": "check handoff"}}})
    strict["physics"].pop("conservation")
    revised = physics.build_plan(sb, extra)["shots"]["A"]
    assert issues(old, revised) and issues(report(revised, "v1"), revised)


def test_custom_family_review() -> None:
    family = dict(physics.BUILTIN_BASELINE_RULES["families"]["state_conservation"],
                  authoring_requires=["state_spec"], veto_axis="logic", veto_max_score=2, video_min_fps=6)
    rules = physics.merge_rules(None, {"families": {"handoff": family}})
    shot = {"id": "A", "physics": {"strict": True, "invariants": ["handoff"]}}
    prof = physics.build_plan({"shots": [shot]}, rules)["shots"]["A"]
    assert "[handoff]" in prof["guardrails"] and "conservation" in prof["contract_warnings"][0]
    assert prof["observation_plan"]["video_min_fps"] == 6
    scores = dict.fromkeys(review_adapter.AXES, 9)
    parsed = review_adapter.parse_omni_output(json.dumps(dict(scores, physics_violations=["handoff"])))
    review_adapter._apply_physics_veto(parsed["breakdown"], parsed["physics_violations"], prof["checks"])
    assert parsed["breakdown"]["logic"] == 2 and parsed["breakdown"]["physics"] == 9


if __name__ == "__main__":
    test_plan_consistency_and_evidence_binding()
    test_custom_family_review()
    test_physics_registry_schema_and_all_six_families()
    test_prompts_animatic_and_vlm_inject_world_physics_contracts()
    test_cli_gates_visual_probes_strict_sha_binding_and_evolution_flywheel()
    print("PASS 6-family physical reality engine, 2x/5-phase visual probes, SHA-bound strict gate, and evolution flywheel")
