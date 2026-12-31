"""Declarative physical-rule registry loader, post-mortem case recorder, and SHA-bound probe ledger."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from viral_video.core import physics_config, settings
from viral_video.domain import physics
from viral_video.storage.registry import read, sha, write


def builtin_rules_path() -> Path:
    return settings.SKILL_ROOT / "config" / "physics_rules.json"


def user_rules_path() -> Path:
    return settings.config_dir() / "physics_rules.json"


def project_rules_path(project: Path) -> Path:
    return project / "physics_rules.json"


def load_merged_rules(project: Path | None = None) -> tuple[dict[str, Any], list[str]]:
    """Load, validate, and merge builtin + user + project `physics_rules.json` layers."""
    return physics_config.load(project, physics.merge_rules)


def current_plan(ep: Path, storyboard=None) -> dict[str, Any]:
    rules, _ = load_merged_rules(ep.parent)
    sb = storyboard if storyboard is not None else read(ep / "storyboard.json", {"shots": []})
    return physics.build_plan(sb, rules)


def record_plan(ep: Path, storyboard) -> None:
    plan = current_plan(ep, storyboard)
    path = ep / "physics_plan.json"
    try:
        previous = read(path)
    except ValueError:
        previous = None  # A derived plan is safe to regenerate from validated source.
    if previous != plan:
        write(path, plan)


def record_failure_case(
    project: Path,
    *,
    family: str,
    case_id: str,
    symptom: str,
    root_cause: str,
    prevention: str,
    trigger: str | None = None,
    global_scope: bool = False,
) -> dict[str, Any]:
    """Persist a generalized post-mortem physical failure archetype into project or global rule overlay."""
    merged_before, _ = load_merged_rules(None if global_scope else project)
    target_path = user_rules_path() if global_scope else project_rules_path(project)
    existing = read(target_path) if target_path.is_file() else None
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    updated_overlay = physics.build_case_overlay(
        existing if isinstance(existing, Mapping) else None,
        family=family,
        case_id=case_id,
        symptom=symptom,
        root_cause=root_cause,
        prevention=prevention,
        updated_on=today,
        trigger=trigger,
        known_families=merged_before["families"],
    )
    write(target_path, updated_overlay)
    merged_after, sources = load_merged_rules(project)
    total_cases = sum(len(f["failure_archetypes"]) for f in merged_after["families"].values())
    return {
        "saved_to": str(target_path),
        "scope": "global" if global_scope else "project",
        "family": family,
        "case_id": case_id,
        "added_trigger": trigger,
        "total_archetypes": total_cases,
        "sources": sources,
    }


def strict_review_issues(ep: Path, shot: Mapping[str, Any], video_path: str | Path, profile: Mapping[str, Any]) -> list[str]:
    """Verify SHA-bound `physics_reports/<sid>.json` + `.assessment.json` when `shot.physics.strict == True`."""
    spec = shot.get("physics")
    if not isinstance(spec, Mapping) or not spec.get("strict"):
        return []
    sid = str(shot["id"])
    folder = ep / "physics_reports"
    report_file = folder / f"{sid}.json"
    probe_img = folder / f"{sid}_video_probe.png"
    assessment_file = folder / f"{sid}.assessment.json"
    if not report_file.is_file() or not probe_img.is_file():
        return [f"{sid}: strict physics enabled — run `viral <PROJECT> physics probe --shot {sid}`"]
    try:
        report_data = read(report_file, {})
        assessment_data = read(assessment_file)
    except ValueError as exc:
        return [f"{sid}: invalid physics evidence JSON: {exc}"]
    if not isinstance(report_data, dict) or not isinstance(report_data.get("samples"), dict):
        return [f"{sid}: missing physics samples; re-run physics probe"]
    samples = report_data["samples"]
    preview = folder / f"{sid}_samples.mp4"
    if not preview.is_file() or sha(preview) != samples.get("sha256"):
        return [f"{sid}: missing or stale physics samples; re-run physics probe"]
    v_path = Path(video_path)
    return physics.validate_physics_assessment(
        sid,
        report_data,
        assessment_data,
        profile=profile,
        video_sha256=sha(v_path) if v_path.is_file() else None,
        probe_sha256=sha(probe_img),
    )
