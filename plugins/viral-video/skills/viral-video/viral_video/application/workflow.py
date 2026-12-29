"""DAG workflow scheduler and quality gate receipt coordinator (zero subprocesses, zero sibling imports)."""
from __future__ import annotations

import shutil
import subprocess as sp
import sys
from graphlib import TopologicalSorter
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from viral_video import adapters
from viral_video.core.context import ProductionContext
from viral_video.core.settings import SKILL_ROOT, preferences_file
from viral_video.core.version import VERSION
from viral_video.domain.style import resolve
from viral_video.quality import inspection as quality
from viral_video.storage import ledger
from viral_video.storage.registry import lock, read


_STAGE_ROUTE_CAPABILITIES: dict[str, tuple[str, ...]] = {
    "creative": ("creative",),
    "script": ("script",),
    "storyboard": ("storyboard",),
    "character": ("image",),
    "scene": ("image",),
    "prop": ("image",),
    "graphics": ("image",),
    "assets": ("image", "edit"),
    "voice": ("speech",),
    "compile": ("continuity",),
    "animatic": ("edit", "image"),
    "render": ("video",),
    "review": ("review",),
}


def doctor() -> dict[str, Any]:
    required = {t: bool(shutil.which(t)) for t in ("ffmpeg", "ffprobe")}
    required.update(pillow=bool(find_spec("PIL")), python=sys.version_info >= (3, 10))
    if required["ffmpeg"]:
        required["libass"] = " ass " in sp.check_output(
            ["ffmpeg", "-hide_banner", "-filters"], text=True, stderr=sp.DEVNULL
        )
    summary = adapters.routing_summary()
    out: dict[str, Any] = dict(
        ok=all(required.values()),
        version=VERSION,
        required=required,
        global_config_path=summary["config_path"],
        global_defaults=summary["global_defaults"],
        effective_routes=summary["effective_routes"],
        providers=adapters.catalog(),
    )
    if summary["routing_warnings"]:
        out["routing_warnings"] = summary["routing_warnings"]
    return out


def graph(ctx: ProductionContext) -> dict[str, list[str]]:
    if not ctx.plan_path.exists():
        raise ValueError("Create creative_plan.json first")
    cfg = read(ctx.plan_path)
    resolve(cfg)
    mode_file = SKILL_ROOT / "modes" / cfg["primary"] / "workflow.json"
    if not mode_file.is_file():
        raise ValueError(f"Missing workflow definition: modes/{cfg['primary']}/workflow.json")
    order = read(mode_file)
    deps: dict[str, list[str]] = {}
    previous: list[str] = []
    for group in order:
        for stage in group:
            deps[stage] = previous
        previous = group
    prod = read(ctx.episode / "production_plan.json", {})
    for name, extra in prod.get("dependencies", {}).items():
        if name not in deps or not isinstance(extra, list):
            raise ValueError("Invalid dependencies")
        deps[name] = list(dict.fromkeys([*deps[name], *extra]))
    if any(not isinstance(v, list) or set(v) - set(deps) for v in deps.values()):
        raise ValueError("Unknown workflow dependency")
    return {k: deps[k] for k in TopologicalSorter(deps).static_order()}


def snapshot(ctx: ProductionContext) -> dict[str, Any]:
    with ledger.connect(ctx.episode) as db:
        return {
            k: ledger.decode(ctx.episode, v)
            for k, v in db.execute("SELECT stage,data FROM receipts WHERE episode=?", (ctx.episode.name,))
        }


def progress(ctx: ProductionContext) -> dict[str, dict[str, Any]]:
    hist = snapshot(ctx)
    results: dict[str, dict[str, Any]] = {}
    for stage, parents in graph(ctx).items():
        row = hist.get(stage, {})
        status = "BLOCKED" if any(results[k]["status"] != "DONE" for k in parents) else "READY"
        fingerprint = None
        if status == "READY" and row:
            files = quality.resolve_files(ctx, stage, row)
            if files and all(f.is_file() for f in files):
                fingerprint = quality.signature(ctx, stage, parents, results, files)
                if fingerprint == row["signature"]:
                    status = "DONE"
        results[stage] = dict(status=status, signature=fingerprint)
    return results


def require(ctx: ProductionContext, stage: str) -> None:
    if progress(ctx)[stage]["status"] == "BLOCKED":
        raise ValueError("BLOCKED: " + stage + " requires accepted upstream artifacts")


def resume_info(ctx: ProductionContext) -> dict[str, Any]:
    result = progress(ctx)
    queue = [k for k, v in result.items() if v["status"] == "READY"]
    latest = {r["stage"]: r for r in quality.history(ctx)}
    summary = adapters.routing_summary()
    eff = summary["effective_routes"]
    ready_routes: dict[str, Any] = {}
    for stg in queue:
        caps = _STAGE_ROUTE_CAPABILITIES.get(stg)
        if not caps:
            continue
        if len(caps) == 1 and caps[0] in eff:
            ready_routes[stg] = eff[caps[0]]
        else:
            ready_routes[stg] = {c: eff[c] for c in caps if c in eff}
    out: dict[str, Any] = dict(
        ready=queue,
        stages=result,
        inspections={k: latest[k] for k in queue if k in latest and latest[k]["status"] != "PASS"},
    )
    if ready_routes:
        out["routes"] = ready_routes
    if summary["routing_warnings"]:
        out["routing_warnings"] = summary["routing_warnings"]
    return out


def finish_stage(
    ctx: ProductionContext,
    stage: str,
    *artifacts: str,
    shot_rows_fn: quality.ShotRowsProvider | None = None,
    assessment_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    assess_path = None
    files: list[str] = []
    it = iter(artifacts)
    for tok in it:
        if tok == "--assess":
            try:
                assess_path = next(it)
            except StopIteration:
                raise ValueError("--assess requires a JSON result file path")
        elif tok.startswith("--assess="):
            assess_path = tok.split("=", 1)[1]
            if not assess_path:
                raise ValueError("--assess requires a JSON result file path")
        else:
            files.append(tok)
    if assessment_data is not None:
        assessment = assessment_data
    elif assess_path:
        ap = Path(assess_path)
        if not ap.is_file():
            raise ValueError(f"Assessment file not found: {ap}")
        assessment = read(ap)
        if not isinstance(assessment, dict):
            raise ValueError("Assessment file must contain a JSON object")
    else:
        assessment = None
    g = graph(ctx)
    return quality.cycle(
        ctx,
        stage,
        tuple(files),
        g,
        lambda: progress(ctx),
        assessment=assessment,
        shot_rows_fn=shot_rows_fn,
        route_resolver_fn=adapters.describe_stage_route,
    )


def checkpoint_batch(
    ctx: ProductionContext,
    batch_path: str | Path,
    *,
    shot_rows_fn: quality.ShotRowsProvider | None = None,
) -> dict[str, Any]:
    """Commit an explicit batch from a single readiness snapshot."""
    raw = read(Path(batch_path))
    items = raw.get("stages") if isinstance(raw, dict) else raw
    if not isinstance(items, list) or not items:
        raise ValueError("checkpoint batch must be a non-empty JSON list or {'stages': [...]}")
    states = progress(ctx)
    seen: set[str] = set()
    prepared: list[tuple[str, list[str], dict[str, Any] | None]] = []
    for idx, entry in enumerate(items, 1):
        if not isinstance(entry, dict) or not str(entry.get("stage", "")).strip():
            raise ValueError(f"checkpoint item #{idx} missing 'stage'")
        stage = str(entry["stage"]).strip()
        if stage in seen or states.get(stage, {}).get("status") != "READY":
            raise ValueError(f"checkpoint requires distinct stages READY at batch start: {stage}")
        seen.add(stage)
        raw_files = entry.get("files") or []
        if not isinstance(raw_files, list) or not raw_files:
            raise ValueError(f"checkpoint item #{idx} ({stage}) missing non-empty 'files'")
        assess_raw = entry.get("assess") if entry.get("assess") is not None else entry.get("assessment")
        if assess_raw is None:
            assess_dict = None
        elif isinstance(assess_raw, dict):
            assess_dict = assess_raw
        elif isinstance(assess_raw, str) and assess_raw.strip():
            assess_file = Path(assess_raw)
            if not assess_file.is_file():
                raise ValueError(f"checkpoint item #{idx} ({stage}) assessment file not found: {assess_file}")
            assess_dict = read(assess_file)
            if not isinstance(assess_dict, dict):
                raise ValueError(f"checkpoint item #{idx} ({stage}) assessment must be a JSON object")
        else:
            raise ValueError(f"checkpoint item #{idx} ({stage}) has invalid 'assessment'")
        prepared.append((stage, [str(f) for f in raw_files], assess_dict))
    results: list[dict[str, Any]] = []
    passed: list[str] = []
    for stage, file_args, assess_dict in prepared:
        res = finish_stage(
            ctx,
            stage,
            *file_args,
            shot_rows_fn=shot_rows_fn,
            assessment_data=assess_dict,
        )
        results.append(res)
        if res.get("status") != "PASS":
            return {"ok": False, "stopped_at": stage, "passed": passed, "results": results}
        passed.append(stage)
    return {"ok": True, "passed": passed, "results": results}


def assess_stage(ctx: ProductionContext, stage: str, result_path: str | Path) -> dict[str, Any]:
    rp = Path(result_path)
    if not rp.is_file():
        raise ValueError(f"Assessment file not found: {rp}")
    data = read(rp)
    if not isinstance(data, dict):
        raise ValueError("Assessment file must contain a JSON object")
    g = graph(ctx)
    return quality.decide(ctx, stage, data, g, lambda: progress(ctx))


def advise(ctx: ProductionContext, stage: str, kind: str) -> dict[str, Any]:
    """Request one external opinion. Never interpret it as a decision or edit."""
    if kind not in ("quality", "repair"):
        raise ValueError("Expected quality or repair")
    name = read(preferences_file(), {}).get("quality", {}).get("reviewer" if kind == "quality" else "repair")
    if not name:
        raise ValueError("Configure a trusted local advisor first")
    g = graph(ctx)
    if stage not in g:
        raise ValueError("Unknown stage")
    rows = quality.history(ctx, stage)
    expected = "PENDING" if kind == "quality" else "REWORK"
    if not rows or rows[-1]["status"] != expected:
        raise ValueError(f"Expected {expected} ticket for {stage}")
    ticket = rows[-1]
    current = progress(ctx)
    files = quality.resolve_files(ctx, stage, ticket)
    if (
        current[stage]["status"] != "READY"
        or not files
        or not all(f.is_file() for f in files)
        or quality.signature(ctx, stage, g[stage], current, files) != ticket["signature"]
    ):
        raise ValueError("Stale inspection. Inspect current artifacts again")
    suggestion = adapters.invoke_external(name, kind, ticket)
    return dict(stage=stage, ticket_id=ticket["id"], status=expected, suggestion=suggestion)


def audit_info(ctx: ProductionContext) -> dict[str, Any]:
    stages = progress(ctx)
    return dict(
        accepted=all(x["status"] == "DONE" for x in stages.values()),
        stages=stages,
        records=quality.history(ctx),
        database=str(ctx.database),
    )


def criteria_map(ctx: ProductionContext) -> dict[str, dict[str, str]]:
    return {k: quality.criteria(ctx, k) for k in graph(ctx)}
