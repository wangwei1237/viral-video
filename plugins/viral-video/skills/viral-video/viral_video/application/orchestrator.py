"""Unified Tier-1 application use-case orchestrator (strict tree trunk above all subsystems)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from viral_video import adapters
from viral_video.application import production, workflow
from viral_video.core.context import ProductionContext
from viral_video.core.settings import auto_viewer, config_dir
from viral_video.creation import scaffold as scaffold_engine, storyboard as sb_engine
from viral_video.domain.plan import mode, video_spec
from viral_video.domain.style import resolve as resolve_style
from viral_video.media import deliver, kenburns, media_prep, subtitle_designer, timeline
from viral_video.ports.contracts import bind_task_recorder
from viral_video.presentation import viewer
from viral_video.quality import approval, asset_check, inspection, verify as mp4_verify
from viral_video.storage import database, ledger
from viral_video.storage.registry import lock, read

VISUAL_MILESTONE_STAGES = frozenset(
    {"character", "scene", "prop", "assets", "compile", "animatic", "render", "review", "editing", "delivery"}
)
PRODUCTION_ACTIONS = frozenset(
    {"compile", "select", "render", "stitch", "status", "review", "judge", "adopt", "recover", "resolve-task", "capabilities"}
)
VIEWER_REFRESH_ACTIONS = frozenset({"compile", "render", "judge", "review", "recover", "resolve-task", "adopt", "stitch"})
CREATIVE_MODEL_STAGES = frozenset({"creative", "script", "storyboard"})
PREVIEWABLE_SERVICES = frozenset({"image", "edit", "speech", "music", "sound", "text", "asr", "search", "continuity", *CREATIVE_MODEL_STAGES})


def _sync_shot_report(ctx: ProductionContext) -> None:
    if (ctx.episode / "storyboard.json").is_file():
        try:
            production.compute_shot_rows(ctx)
        except Exception:
            pass


def _refresh_viewer(ctx: ProductionContext, *, quiet: bool = True) -> None:
    if not auto_viewer():
        return
    _sync_shot_report(ctx)
    viewer.refresh(ctx, quiet=quiet)


def _export_delivery_bundle(plan_path: Path, master: Path) -> dict[str, Any]:
    plan = read(plan_path)
    renderer = timeline.sync_timeline(plan, master, init=False)
    if renderer == "ass":
        subtitle_designer.run_subtitles(plan, master, "apply")
    report = deliver.export_editions(plan, master, renderer=renderer)
    mp4_verify.verify_delivery_mp4(Path("final_clean.mp4"), plan)
    mp4_verify.verify_delivery_mp4(Path("final.mp4"), plan)
    return report


def _run_production_action(ctx: ProductionContext, action: str, argv: list[str]) -> dict[str, Any]:
    def check_render_ready() -> None:
        if workflow.progress(ctx)["render"]["status"] == "BLOCKED":
            raise ValueError("BLOCKED: run resume and finish prerequisites")

    def check_stitch_ready(needs_auto_speech: bool) -> None:
        if needs_auto_speech and workflow.progress(ctx)["render"]["status"] != "DONE":
            raise ValueError("Complete render before automated speech")
        workflow.require(ctx, "editing")

    result = production.execute_action(
        ctx,
        action,
        argv,
        check_render_ready=check_render_ready,
        check_stitch_ready=check_stitch_ready,
        on_batch_complete=lambda receipt: workflow.mark_rendered(ctx, receipt),
    )
    if action in VIEWER_REFRESH_ACTIONS and not (action == "render" and "--dry-run" in argv):
        _refresh_viewer(ctx, quiet=True)
    return result


def _run_storyboard_subcommand(ctx: ProductionContext, argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Storyboard validation, compilation, animatic, estimation, and chain graph.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--scene", type=int, default=None)

    p_cmp = sub.add_parser("compile")
    p_cmp.add_argument("--mode", choices=["drama", "narration"], default="drama")
    p_cmp.add_argument("--provider", default=None)
    p_cmp.add_argument("--resolution", default=None)
    p_cmp.add_argument("--ratio", default=None)
    p_cmp.add_argument("--narrator-voice", default=None)

    p_anim = sub.add_parser("animatic")
    p_anim.add_argument("--shots-per-image", type=int, choices=[1, 2, 3], default=1)
    p_anim.add_argument("--model", default="")
    p_anim.add_argument("--size", default=None)
    p_anim.add_argument("--generate", action="store_true")
    p_anim.add_argument("--force", action="store_true")
    p_anim.add_argument("--confirm", action="store_true")
    p_anim.add_argument("--unconfirm", action="store_true")

    sub.add_parser("estimate")

    p_gr = sub.add_parser("graph")
    p_gr.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "validate":
        return sb_engine.validate_storyboard(ctx, scene_num=args.scene)

    if args.cmd == "graph":
        print(sb_engine.format_chain_graph(ctx, as_json=args.json))
        return 0

    if args.cmd == "estimate":
        out = _run_production_action(ctx, "render", ["--dry-run"])
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "compile":
        out = _run_production_action(ctx, "compile", ["--narrator-voice", args.narrator_voice] if args.narrator_voice else [])
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "animatic":
        if args.confirm:
            panel_dir = approval.confirm_panels(ctx.episode)
            print(f"confirmed {panel_dir}")
            _refresh_viewer(ctx, quiet=True)
            return 0
        if args.unconfirm:
            confirm_path = approval.unconfirm_panels(ctx.episode)
            print(f"removed confirmation marker: {confirm_path}")
            _refresh_viewer(ctx, quiet=True)
            return 0
        if args.generate:
            workflow.require(ctx, "animatic")

        built = sb_engine.build_animatic_manifest(
            ctx,
            model=args.model,
            size=args.size,
            shots_per_image=args.shots_per_image,
        )
        manifest = built["manifest_data"]
        panel_dir = built["panel_dir"]
        manifest_path = built["manifest_path"]
        confirm_path = built["confirm_path"]

        if args.generate:
            prev_phase = os.environ.get("VIRAL_PHASE")
            os.environ["VIRAL_PHASE"] = "animatic"
            try:
                for item in manifest["panels"]:
                    prefix = item["id"]
                    if not args.force and sb_engine.find_generated_panel_images(panel_dir, prefix):
                        print(f"[animatic] skip {prefix}: image already exists", file=sys.stderr)
                        continue
                    prompt_text = Path(item["prompt"]).read_text(encoding="utf-8")
                    images = [ref["path"] for ref in item["reference_images"]]
                    adapters.execute_service(
                        "edit" if images else "image",
                        dict(
                            images=images,
                            directory=str(panel_dir),
                            name=prefix,
                            prompt=prompt_text,
                            size=manifest["size"],
                            model=args.model,
                        ),
                    )
                sb_engine.refresh_animatic_images(panel_dir, manifest_path, confirm_path, manifest)
            finally:
                if prev_phase is None:
                    os.environ.pop("VIRAL_PHASE", None)
                else:
                    os.environ["VIRAL_PHASE"] = prev_phase

        _refresh_viewer(ctx, quiet=True)
        print(
            json.dumps(
                {
                    "panel_dir": str(panel_dir),
                    "manifest": str(manifest_path),
                    "generate_script": str(built["script_path"]),
                    "panels": len(manifest["panels"]),
                    "confirmed": confirm_path.exists(),
                    "next": f"Review generated panel images, then run `viral {ctx.project.name} storyboard animatic --confirm` before video render.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 0


def _parse_service_run_args(argv: list[str]) -> tuple[str | None, str | None, str | None]:
    """Parse optional `[request.json] [--provider SPEC] [--model ID]` for service/creative runs."""
    req_path: str | None = None
    provider: str | None = None
    model: str | None = None
    it = iter(argv)
    for tok in it:
        if tok == "--provider":
            try:
                provider = next(it)
            except StopIteration:
                raise ValueError("--provider requires a value")
        elif tok.startswith("--provider="):
            provider = tok.split("=", 1)[1]
        elif tok == "--model":
            try:
                model = next(it)
            except StopIteration:
                raise ValueError("--model requires a value")
        elif tok.startswith("--model="):
            model = tok.split("=", 1)[1]
        elif tok.startswith("-"):
            raise ValueError(f"Unknown option: {tok}")
        elif req_path is None:
            req_path = tok
        else:
            raise ValueError(f"Unexpected argument: {tok}")
    return req_path, (provider.strip() if provider else None), (model.strip() if model else None)


def _merge_service_overrides(ctx: ProductionContext) -> dict[str, Any]:
    """Merge creative/service routing overrides in ascending priority:
    creative_plan.json['creative_models'] < production_plan.json['services'] < env VIRAL_*_MODEL.
    """
    merged: dict[str, Any] = {}
    if ctx.plan_path.exists():
        try:
            plan_cfg = read(ctx.plan_path, {})
        except (ValueError, OSError):
            plan_cfg = {}
        if isinstance(plan_cfg, dict):
            cm = plan_cfg.get("creative_models")
            if isinstance(cm, str) and cm.strip():
                for stg in CREATIVE_MODEL_STAGES:
                    merged[stg] = cm.strip()
            elif isinstance(cm, dict):
                for k, v in cm.items():
                    if isinstance(v, str) and v.strip():
                        merged[str(k)] = v.strip()

    prod_cfg = read(ctx.episode / "production_plan.json", {})
    if isinstance(prod_cfg, dict) and isinstance(prod_cfg.get("services"), dict):
        merged.update(prod_cfg["services"])

    writing_env = os.environ.get("VIRAL_WRITING_MODEL", "").strip()
    if writing_env:
        for stg in CREATIVE_MODEL_STAGES:
            merged[stg] = writing_env
    for stg, env_key in (
        ("creative", "VIRAL_CREATIVE_MODEL"),
        ("script", "VIRAL_SCRIPT_MODEL"),
        ("storyboard", "VIRAL_STORYBOARD_MODEL"),
    ):
        val = os.environ.get(env_key, "").strip()
        if val:
            merged[stg] = val
    return merged


def _run_stage_or_service(ctx: ProductionContext, name: str, argv: list[str]) -> Any:
    if name in ("compile", "render", "stitch", "status"):
        return _run_production_action(ctx, name, argv)
    if name == "animatic":
        _run_storyboard_subcommand(ctx, ["animatic", *argv])
        return None
    if name in ("timeline", "subtitle", "delivery"):
        workflow.require(ctx, name)
        master = Path(argv[0]).resolve(strict=True)
        snaps = workflow.snapshot(ctx)
        if str(master) not in snaps["editing"]["files"]:
            raise ValueError("Master changed since editing")
        if name == "delivery":
            if str(master) not in snaps["quality"]["files"]:
                raise ValueError("Unreviewed master")
            _export_delivery_bundle(ctx.plan_path, master)
            _refresh_viewer(ctx, quiet=True)
            return None
        timeline.sync_timeline(ctx.plan_path, master, init=(name == "timeline"))
        return None

    if name in PREVIEWABLE_SERVICES:
        req_path, provider_flag, model_flag = _parse_service_run_args(argv)
        if name in CREATIVE_MODEL_STAGES and req_path is None:
            route = adapters.describe_stage_route(name, requested=provider_flag or model_flag)
            out: dict[str, Any] = dict(route, stage=name)
            if ctx.plan_path.exists():
                g = workflow.graph(ctx)
                if name in g:
                    out["dependencies"] = g[name]
                    out["status"] = workflow.progress(ctx)[name]
            return out
        if req_path is None:
            raise ValueError(f"Usage: run {name} <request.json> [--provider SPEC] [--model MODEL]")
        if ctx.intent == "production" and ctx.plan_path.exists():
            states = workflow.progress(ctx)
            if name in ("image", "edit"):
                active = ("character", "scene", "prop", "graphics", "assets", "animatic")
                if not any(states.get(k, {}).get("status") == "READY" for k in active):
                    raise ValueError(f"BLOCKED: {name} requires an active visual/animatic stage or use preview")
            elif name == "speech":
                if "voice" in states and states["voice"]["status"] == "BLOCKED":
                    raise ValueError("BLOCKED: speech requires voice prerequisites or use preview")
            elif name in ("music", "sound"):
                if "sound" in states and states["sound"]["status"] == "BLOCKED":
                    raise ValueError(f"BLOCKED: {name} requires sound prerequisites or use preview")
            elif name in CREATIVE_MODEL_STAGES:
                if name in states and states[name]["status"] == "BLOCKED":
                    raise ValueError(f"BLOCKED: {name} requires accepted upstream artifacts or use preview")
        payload = dict(read(Path(req_path)))
        if model_flag:
            payload["model"] = model_flag
        return adapters.execute_service(name, payload, name=provider_flag)

    g = workflow.graph(ctx)
    if name in g:
        return dict(delegate="agent", stage=name, dependencies=g[name], status=workflow.progress(ctx)[name])
    raise ValueError("Unknown stage " + name)


def dispatch(ctx: ProductionContext, command: str, argv: list[str]) -> int:
    bind_task_recorder(ledger.record_task)
    os.environ["VIRAL_SERVICES"] = json.dumps(_merge_service_overrides(ctx))

    if command == "gate":
        if argv[:1] != ["check"] or len(argv) < 2:
            raise ValueError("gate check STAGE")
        stage = {"final": "delivery"}.get(argv[1], argv[1])
        states = workflow.progress(ctx)
        ok = all(s["status"] == "DONE" for s in states.values()) if stage == "all" else states[stage]["status"] == "DONE"
        print(json.dumps(dict(passed=ok, stages=states), ensure_ascii=False))
        return 0 if ok else 1

    if command == "storyboard":
        if argv[:1] == ["estimate"]:
            result = _run_production_action(ctx, "render", ["--dry-run", *argv[1:]])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if argv[:1] == ["compile"]:
            result = _run_production_action(ctx, "compile", argv[1:])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        return _run_storyboard_subcommand(ctx, argv)

    if command == "viewer":
        target_ctx = viewer.resolve_target_context(ctx, argv)
        _sync_shot_report(target_ctx)
        return viewer.run_viewer(target_ctx, argv)

    if command == "scaffold":
        return scaffold_engine.run_scaffold(ctx, argv)

    if command == "asset-check":
        ep_arg = argv[argv.index("--episode") + 1] if "--episode" in argv else os.environ.get("VIRAL_EPISODE", "001")
        filtered = []
        skip = False
        for i, tok in enumerate(argv):
            if skip:
                skip = False
                continue
            if tok == "--episode":
                skip = True
                continue
            filtered.append(tok)
        return asset_check.run_cli(ctx.project, ep_arg, filtered)

    if command == "media":
        print(json.dumps(media_prep.run_media_prep(argv), ensure_ascii=False, indent=2))
        return 0

    if command == "motion":
        print(json.dumps(kenburns.run_kenburns(argv), ensure_ascii=False, indent=2))
        return 0

    if command == "subtitles":
        if len(argv) != 3:
            raise ValueError("Usage: subtitles <creative_plan.json> <master.mp4> <preview|apply>")
        subtitle_designer.run_subtitles(argv[0], argv[1], argv[2])
        return 0

    if command == "timeline":
        if len(argv) < 2:
            raise ValueError("Usage: timeline <creative_plan.json> <master.mp4> [--sync]")
        timeline.sync_timeline(argv[0], argv[1], init=("--sync" not in argv[2:]))
        return 0

    if command == "deliver":
        if len(argv) != 2:
            raise ValueError("Usage: deliver <creative_plan.json> <master.mp4>")
        _export_delivery_bundle(Path(argv[0]), Path(argv[1]))
        return 0

    if command == "plan":
        if not argv:
            raise ValueError("Usage: plan <creative_plan.json> [--spec | --field <name>]")
        plan_obj = read(Path(argv[0]))
        actual = mode(plan_obj)
        if len(argv) == 1:
            print(actual)
        elif argv[1] == "--spec":
            spec = video_spec(plan_obj)
            spec["production_mode"] = actual
            print(json.dumps(spec, ensure_ascii=False))
        elif argv[1] == "--field" and len(argv) == 3:
            spec = video_spec(plan_obj)
            spec["production_mode"] = actual
            print(spec[argv[2]])
        else:
            raise ValueError("Usage: plan <creative_plan.json> [--spec | --field <name>]")
        return 0

    if command == "style":
        if len(argv) != 1:
            raise ValueError("Usage: style <creative_plan.json>")
        print(json.dumps(resolve_style(read(Path(argv[0]))), ensure_ascii=False, indent=2))
        return 0

    if command == "verify":
        if not argv:
            raise ValueError("Usage: verify <mp4_path> [creative_plan.json]")
        checks = mp4_verify.verify_delivery_mp4(argv[0], argv[1] if len(argv) > 1 else None)
        print(json.dumps(checks, ensure_ascii=False))
        return 0

    if command in PRODUCTION_ACTIONS:
        result = _run_production_action(ctx, command, argv)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if command == "preview":
        if not argv or argv[0] not in PREVIEWABLE_SERVICES:
            raise ValueError("Choose an isolated service to preview")
        result = _run_stage_or_service(ctx, argv[0], argv[1:])
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if command in ("check", "doctor"):
        res = workflow.doctor()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if res.get("ok") is False else 0

    if command == "providers":
        print(json.dumps(adapters.catalog(), ensure_ascii=False, indent=2))
        return 0

    if command == "models":
        ap = argparse.ArgumentParser(prog="viral PROJECT models")
        ap.add_argument("--provider", default=None, help="Filter by vendor: bailian, volc_ark (arkcli), minimax (mmx), openai")
        ap.add_argument("--modality", default=None, help="Filter by capability: video, image, edit, speech, review, text, creative, script, storyboard, asr, search")
        ap.add_argument("--live", action="store_true", help="Query installed vendor CLIs in real time for latest catalog models")
        ap.add_argument("--limit", type=int, default=6, help="Max live models per modality (default: 6)")
        m_args = ap.parse_args(argv)
        print(
            json.dumps(
                adapters.discover_models(
                    provider=m_args.provider,
                    modality=m_args.modality,
                    live=m_args.live,
                    limit=max(1, m_args.limit),
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if command == "events":
        print(json.dumps(ledger.events(ctx.episode), ensure_ascii=False, indent=2))
        return 0

    if command == "workflow":
        print(json.dumps(workflow.graph(ctx), ensure_ascii=False, indent=2))
        return 0

    if command == "resume":
        print(json.dumps(workflow.resume_info(ctx), ensure_ascii=False, indent=2))
        return 0

    if command in ("finish", "inspect"):
        res = workflow.finish_stage(ctx, argv[0], *argv[1:], shot_rows_fn=production.compute_shot_rows)
        if res.get("status") == "PASS" and res.get("stage") in VISUAL_MILESTONE_STAGES:
            _refresh_viewer(ctx, quiet=True)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if command == "require":
        workflow.require(ctx, argv[0])
        return 0

    if command == "assess":
        res = workflow.assess_stage(ctx, argv[0], argv[1])
        if res.get("status") == "PASS" and res.get("stage") in VISUAL_MILESTONE_STAGES:
            _refresh_viewer(ctx, quiet=True)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if command == "history":
        print(json.dumps(inspection.history(ctx, argv[0] if argv else None), ensure_ascii=False, indent=2))
        return 0

    if command == "audit":
        print(json.dumps(workflow.audit_info(ctx), ensure_ascii=False, indent=2))
        return 0

    if command == "criteria":
        print(json.dumps(workflow.criteria_map(ctx), ensure_ascii=False, indent=2))
        return 0

    if command == "run":
        res = _run_stage_or_service(ctx, argv[0], argv[1:])
        if res is not None:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if command == "estimate":
        res = _run_production_action(ctx, "render", ["--dry-run", *argv])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if command == "paths":
        print(
            json.dumps(
                dict(
                    project=str(ctx.project),
                    episode=str(ctx.episode),
                    database=str(ctx.database),
                    config=str(config_dir()),
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if command == "relocate":
        with lock(ctx.project / "relocate"):
            res = database.relocate(ctx.project, argv[0])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    raise ValueError("Unknown command: " + command)
