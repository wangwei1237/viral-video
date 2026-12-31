"""Unified Tier-1 application use-case orchestrator (strict tree trunk above all subsystems)."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from viral_video import adapters
from viral_video.application import production, workflow
from viral_video.core.context import ProductionContext, sync_routing_env
from viral_video.core.settings import auto_viewer, config_dir, image_concurrency, preferences_file, providers_file, safe_workspace_path
from viral_video.creation import scaffold as scaffold_engine, storyboard as sb_engine
from viral_video.domain import physics
from viral_video.domain.plan import mode, video_spec
from viral_video.domain.style import resolve as resolve_style
from viral_video.media import deliver, kenburns, media_prep, physics_probe, subtitle_designer, timeline
from viral_video.ports.contracts import bind_task_recorder
from viral_video.presentation import viewer
from viral_video.quality import approval, asset_check, inspection, verify as mp4_verify
from viral_video.storage import database, ledger, physics_store
from viral_video.storage.registry import lock, read

VISUAL_MILESTONE_STAGES = frozenset(
    {"character", "scene", "prop", "assets", "compile", "animatic", "render", "review", "editing", "delivery"}
)
PRODUCTION_ACTIONS = frozenset(
    {"sync-preview", "compile", "select", "render", "stitch", "status", "review", "judge", "adopt", "recover", "resolve-task", "capabilities"}
)
VIEWER_REFRESH_ACTIONS = frozenset({"compile", "render", "judge", "review", "recover", "resolve-task", "adopt", "stitch"})
CREATIVE_MODEL_STAGES = frozenset({"creative", "script", "storyboard"})
PREVIEWABLE_SERVICES = frozenset({"image", "edit", "image-batch", "speech", "music", "sound", "text", "asr", "search", "continuity", *CREATIVE_MODEL_STAGES})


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
    )
    if action in VIEWER_REFRESH_ACTIONS and not (action == "render" and "--dry-run" in argv):
        _refresh_viewer(ctx, quiet=True)
    return result


def _load_episode_shots_and_scenes(ctx: ProductionContext) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sb_file = ctx.episode / "storyboard.json"
    if sb_file.is_file():
        sb = read(sb_file, {})
        if isinstance(sb, dict):
            return list(sb.get("shots") or []), list(sb.get("scenes") or [])
    scenes_dir = ctx.episode / "scenes"
    scene_files = sorted(scenes_dir.glob("scene-*.json")) if scenes_dir.is_dir() else []
    if scene_files:
        shots: list[dict[str, Any]] = []
        scenes: list[dict[str, Any]] = []
        for sf in scene_files:
            data = read(sf, {})
            if isinstance(data, dict):
                if isinstance(data.get("scene"), dict):
                    scenes.append(data["scene"])
                shots.extend(sh for sh in (data.get("shots") or []) if isinstance(sh, dict))
        return shots, scenes
    raise ValueError(f"No compiled storyboard.json or scenes/scene-*.json found in {ctx.episode}")


def _run_physics_subcommand(ctx: ProductionContext, argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog=f"viral {ctx.project.name} physics", description="World-model physical invariant profiler, visual diagnostic probe, and rule evolution ledger.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("rules", help="Show merged 3-layer physical invariant families and failure archetypes")

    p_prof = sub.add_parser("profile", help="Profile storyboard shots across all physical invariant families")
    p_prof.add_argument("--shot", default=None, help="Filter to a single shot ID (e.g., S01-004)")

    p_probe = sub.add_parser("probe", help="Render 2x animatic crops, 5-phase strips and continuous physics previews")
    p_probe.add_argument("--shot", default=None, help="Probe a single shot ID")

    p_rec = sub.add_parser("record-case", help="Encode a generalized post-mortem physical failure archetype into project or global rules")
    p_rec.add_argument("--family", required=True, help="Target physical invariant family ID")
    p_rec.add_argument("--id", dest="case_id", required=True, help="Unique snake_case failure archetype ID")
    p_rec.add_argument("--symptom", required=True, help="Observable physical violation symptom (>=6 chars)")
    p_rec.add_argument("--root-cause", required=True, help="Generative/observational root cause (>=6 chars)")
    p_rec.add_argument("--prevention", required=True, help="Prompt/probe prevention rule (>=6 chars)")
    p_rec.add_argument("--trigger", default=None, help="Optional regex cue to auto-trigger this family on future shots")
    p_rec.add_argument("--global", dest="global_scope", action="store_true", help="Save to user VIRAL_CONFIG_DIR/physics_rules.json instead of project overlay")

    args = ap.parse_args(argv)

    if args.cmd == "rules":
        rules, sources = physics_store.load_merged_rules(ctx.project)
        print(
            json.dumps(
                {
                    "version": rules["version"],
                    "updated_on": rules["updated_on"],
                    "sources": sources,
                    "family_count": len(rules["families"]),
                    "total_archetypes": sum(len(f["failure_archetypes"]) for f in rules["families"].values()),
                    "families": rules["families"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.cmd == "profile":
        rules, sources = physics_store.load_merged_rules(ctx.project)
        shots, scenes = _load_episode_shots_and_scenes(ctx)
        prof = physics.profile_storyboard(shots, scenes=scenes, rules=rules)
        prof["sources"] = sources
        if args.shot:
            matched = [s for s in prof["shots"] if s["shot"] == args.shot]
            if not matched:
                raise ValueError(f"Unknown shot {args.shot!r}")
            prof["shots"] = matched
        print(json.dumps(prof, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "probe":
        shots, scenes = _load_episode_shots_and_scenes(ctx)
        summary = physics_probe.run_probes(ctx.project, ctx.episode, shots, scenes, target_shot=args.shot)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "record-case":
        res = physics_store.record_failure_case(
            ctx.project,
            family=args.family,
            case_id=args.case_id,
            symptom=args.symptom,
            root_cause=args.root_cause,
            prevention=args.prevention,
            trigger=args.trigger,
            global_scope=bool(args.global_scope),
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    return 0


def _run_storyboard_subcommand(ctx: ProductionContext, argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Storyboard validation, compilation, animatic, estimation, and chain graph.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--scene", type=int, default=None)

    p_anim = sub.add_parser("animatic")
    p_anim.add_argument("--shots-per-image", type=int, choices=[1, 2, 3], default=1)
    p_anim.add_argument("--model", default="")
    p_anim.add_argument("--size", default=None)
    p_anim.add_argument("--generate", action="store_true")
    p_anim.add_argument("--concurrency", type=int, default=image_concurrency())
    p_anim.add_argument("--force", action="store_true")
    p_anim.add_argument("--confirm", action="store_true")
    p_anim.add_argument("--unconfirm", action="store_true")

    p_gr = sub.add_parser("graph")
    p_gr.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "validate":
        return sb_engine.validate_storyboard(ctx, scene_num=args.scene)

    if args.cmd == "graph":
        print(sb_engine.format_chain_graph(ctx, as_json=args.json))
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
                pending: list[dict[str, Any]] = []
                for item in manifest["panels"]:
                    prefix = item["id"]
                    if not args.force and sb_engine.find_generated_panel_images(panel_dir, prefix):
                        print(f"[animatic] skip {prefix}: image already exists", file=sys.stderr)
                        continue
                    pending.append(item)

                def _gen_panel(item: dict[str, Any]) -> str:
                    prefix = item["id"]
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
                    return prefix

                workers = max(1, min(int(args.concurrency or 1), len(pending) or 1))
                if workers > 1 and len(pending) > 1:
                    errors: list[str] = []
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futs = {pool.submit(_gen_panel, item): item["id"] for item in pending}
                        for fut in as_completed(futs):
                            pid = futs[fut]
                            try:
                                fut.result()
                            except Exception as exc:
                                errors.append(f"{pid}: {exc}")
                    if errors:
                        raise RuntimeError("Animatic generation failed: " + "; ".join(errors))
                else:
                    for item in pending:
                        _gen_panel(item)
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


def _run_image_batch(
    payload: dict[str, Any],
    *,
    provider_flag: str | None = None,
    model_flag: str | None = None,
    concurrency_override: int | None = None,
) -> dict[str, Any]:
    """Execute a dependency-aware wave batch of image/edit requests concurrently."""
    items = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        raise ValueError("image-batch requires non-empty 'items' list")
    workers = max(1, min(8, int(concurrency_override or payload.get("concurrency") or image_concurrency())))
    by_id: dict[str, dict[str, Any]] = {}
    for idx, raw in enumerate(items, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"image-batch item #{idx} must be an object")
        iid = str(raw.get("id") or raw.get("name") or f"item-{idx}").strip()
        if iid in by_id:
            raise ValueError(f"Duplicate image-batch id: {iid}")
        by_id[iid] = dict(raw, _id=iid)

    for iid, item in by_id.items():
        for dep in item.get("depends_on") or []:
            if dep not in by_id:
                raise ValueError(f"image-batch item {iid} depends on unknown id {dep}")

    resolved_files: dict[str, str] = {}
    results: dict[str, Any] = {}
    remaining = set(by_id.keys())
    waves: list[list[str]] = []

    def _run_one(item: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
        mode_name = str(item.get("mode") or ("edit" if item.get("images") else "image")).strip()
        if mode_name not in ("image", "edit"):
            raise ValueError(f"image-batch invalid mode: {mode_name}")
        req = {k: v for k, v in item.items() if k not in ("id", "_id", "mode", "depends_on")}
        if model_flag and not req.get("model"):
            req["model"] = model_flag
        if req.get("images"):
            resolved_imgs: list[str] = []
            for img in req["images"]:
                s = str(img)
                if s.startswith("@"):
                    ref_id = s[1:]
                    if ref_id not in resolved_files:
                        raise ValueError(f"Unresolved @ref {s} in image-batch item {item['_id']}")
                    resolved_imgs.append(resolved_files[ref_id])
                else:
                    resolved_imgs.append(s)
            req["images"] = resolved_imgs
        out_dir = Path(str(req["directory"]))
        name_prefix = str(req["name"])
        res = adapters.execute_service(mode_name, req, name=provider_flag)
        matches = sorted(
            p for p in out_dir.glob(f"{name_prefix}*")
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
        )
        out_path = str(matches[-1]) if matches else ""
        return item["_id"], res, out_path

    while remaining:
        wave = sorted(
            iid for iid in remaining
            if all(dep not in remaining for dep in (by_id[iid].get("depends_on") or []))
        )
        if not wave:
            raise ValueError("Cyclic depends_on detected in image-batch")
        waves.append(wave)
        wave_workers = max(1, min(workers, len(wave)))
        if wave_workers > 1:
            errors: list[str] = []
            with ThreadPoolExecutor(max_workers=wave_workers) as pool:
                futs = {pool.submit(_run_one, by_id[iid]): iid for iid in wave}
                for fut in as_completed(futs):
                    iid = futs[fut]
                    try:
                        rid, res, out_path = fut.result()
                        results[rid] = dict(res, file=out_path)
                        if out_path:
                            resolved_files[rid] = out_path
                    except Exception as exc:
                        errors.append(f"{iid}: {exc}")
            if errors:
                raise RuntimeError("image-batch failed: " + "; ".join(errors))
        else:
            for iid in wave:
                rid, res, out_path = _run_one(by_id[iid])
                results[rid] = dict(res, file=out_path)
                if out_path:
                    resolved_files[rid] = out_path
        remaining.difference_update(wave)

    return {"concurrency": workers, "waves": waves, "files": resolved_files, "results": results}


def _parse_service_run_args(argv: list[str]) -> tuple[str | None, str | None, str | None, int | None]:
    """Parse optional `[request.json] [--provider SPEC] [--model ID] [--concurrency N]` for service/creative runs."""
    req_path: str | None = None
    provider: str | None = None
    model: str | None = None
    concurrency: int | None = None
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
        elif tok == "--concurrency":
            try:
                concurrency = int(next(it))
            except (StopIteration, ValueError):
                raise ValueError("--concurrency requires an integer value")
        elif tok.startswith("--concurrency="):
            concurrency = int(tok.split("=", 1)[1])
        elif tok.startswith("-"):
            raise ValueError(f"Unknown option: {tok}")
        elif req_path is None:
            req_path = tok
        else:
            raise ValueError(f"Unexpected argument: {tok}")
    return req_path, (provider.strip() if provider else None), (model.strip() if model else None), concurrency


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
            report = _export_delivery_bundle(ctx.plan_path, master)
            _refresh_viewer(ctx, quiet=True)
            return report
        timeline.sync_timeline(ctx.plan_path, master, init=(name == "timeline"))
        return None

    if name in PREVIEWABLE_SERVICES:
        req_path, provider_flag, model_flag, concurrency_flag = _parse_service_run_args(argv)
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
            if name in ("image", "edit", "image-batch"):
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
        if name == "image-batch":
            return _run_image_batch(
                payload,
                provider_flag=provider_flag,
                model_flag=model_flag,
                concurrency_override=concurrency_flag,
            )
        if model_flag:
            payload["model"] = model_flag
        return adapters.execute_service(name, payload, name=provider_flag)

    g = workflow.graph(ctx)
    if name in g:
        return dict(delegate="agent", stage=name, dependencies=g[name], status=workflow.progress(ctx)[name])
    raise ValueError("Unknown stage " + name)


def dispatch(ctx: ProductionContext, command: str, argv: list[str]) -> int:
    bind_task_recorder(ledger.record_task)
    sync_routing_env(ctx)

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

    if command == "physics":
        return _run_physics_subcommand(ctx, argv)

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
        report = _export_delivery_bundle(Path(argv[0]), Path(argv[1]))
        print(json.dumps(report, ensure_ascii=False, indent=2))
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
        if argv and argv[0] in ("describe", "compare", "match", "audit"):
            verb = argv[0]
            ap = argparse.ArgumentParser(prog=f"viral PROJECT models {verb}", allow_abbrev=False)
            if verb in ("describe", "compare"):
                ap.add_argument("names", nargs=1 if verb == "describe" else "+")
                rows = adapters.describe_models(ap.parse_args(argv[1:]).names)
                result = rows[0] if verb == "describe" else rows
            else:
                if verb == "match":
                    ap.add_argument("--shot", required=True)
                args = ap.parse_args(argv[1:])
                result = _run_production_action(ctx, "model-audit", [args.shot] if verb == "match" else [])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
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

    if command == "cost":
        log = ctx.episode / "logs/model_calls.jsonl"
        records: list[dict[str, Any]] = []
        if log.is_file():
            for line in log.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                    if isinstance(rec, dict):
                        records.append(rec)
                except ValueError:
                    continue
        summary = adapters.summarize_costs(records)
        summary["project"] = ctx.project.name
        summary["episode"] = ctx.episode.name
        summary["log_entries"] = len(records)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if command == "config":
        sub = argv[0] if argv else "show"
        if sub == "show":
            print(
                json.dumps(
                    {
                        "config_dir": str(config_dir()),
                        "providers_file": str(providers_file()),
                        "preferences_file": str(preferences_file()),
                        "inline_providers_json": bool(os.environ.get("VIRAL_PROVIDERS_JSON", "").strip()),
                        "routing": adapters.routing_summary(),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if sub == "sync-sandbox":
            if len(argv) != 2:
                raise ValueError("Usage: config sync-sandbox <destination_dir>")
            dest = safe_workspace_path(Path(argv[1]).expanduser())
            dest.mkdir(parents=True, exist_ok=True)
            copied: list[str] = []
            for src in (providers_file(), preferences_file()):
                if src.is_file():
                    target = dest / src.name
                    shutil.copy2(src, target)
                    try:
                        os.chmod(target, 0o600)
                    except OSError:
                        pass
                    copied.append(str(target))
            print(
                json.dumps(
                    {
                        "destination": str(dest),
                        "copied": copied,
                        "export_hint": f'export VIRAL_CONFIG_DIR="{dest}"',
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        raise ValueError("Usage: config <show | sync-sandbox <destination_dir>>")

    if command == "workflow":
        print(json.dumps(workflow.graph(ctx), ensure_ascii=False, indent=2))
        return 0

    if command == "resume":
        print(json.dumps(workflow.resume_info(ctx), ensure_ascii=False, indent=2))
        return 0

    if command == "advise":
        if len(argv) != 2:
            raise ValueError("Usage: advise STAGE quality|repair")
        print(json.dumps(workflow.advise(ctx, *argv), ensure_ascii=False, indent=2))
        return 0

    if command in ("finish", "inspect"):
        res = workflow.finish_stage(ctx, argv[0], *argv[1:], shot_rows_fn=production.compute_shot_rows)
        if res.get("status") == "PASS" and res.get("stage") in VISUAL_MILESTONE_STAGES:
            _refresh_viewer(ctx, quiet=True)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if command == "checkpoint":
        if len(argv) != 1:
            raise ValueError("Usage: checkpoint <batch.json>")
        res = workflow.checkpoint_batch(ctx, argv[0], shot_rows_fn=production.compute_shot_rows)
        if any(s in VISUAL_MILESTONE_STAGES for s in res.get("passed", [])):
            _refresh_viewer(ctx, quiet=True)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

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
