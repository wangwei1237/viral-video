"""Immutable production context bound once at the CLI root and passed down the call tree."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from viral_video.core.settings import safe_workspace_path


@dataclass(frozen=True)
class ProductionContext:
    project: Path
    episode: Path
    intent: str = "production"

    @property
    def database(self) -> Path:
        return self.project / "production.db"

    @property
    def plan_path(self) -> Path:
        return self.project / "creative_plan.json"


def normalize_episode_id(value: str | int) -> str:
    token = str(value).removeprefix("episode-")
    if not token.isdigit():
        raise ValueError("Invalid episode")
    return "episode-" + token


def resolve_projects_dir(name: str) -> Path:
    explicit = os.getenv("VIRAL_PROJECTS_DIR")
    cwd = Path.cwd()
    if explicit:
        base = Path(explicit).expanduser().resolve()
    else:
        base = cwd / "projects"
        for parent in (cwd, *cwd.parents):
            if parent.name == name and (parent / "creative_plan.json").is_file():
                base = parent.parent
                break
            if (parent / "projects" / name).is_dir():
                base = parent / "projects"
                break
    project = safe_workspace_path(base / name)
    if project.parent != base or project.name != name:
        raise ValueError("Project symlink escapes workspace")
    eid = os.environ.get("VIRAL_EPISODE", "001")
    ep = project / normalize_episode_id(eid)
    if safe_workspace_path(ep) != ep or (project / "production.db").is_symlink():
        raise ValueError("Unsafe episode or database link")
    return base


def current() -> ProductionContext:
    ep = Path(os.environ["VIRAL_EP"])
    return ProductionContext(ep.parent, ep, os.environ.get("VIRAL_INTENT", "production"))


def bind(name: str, intent: str = "production") -> ProductionContext:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("Invalid project id")
    eid = os.environ.setdefault("VIRAL_EPISODE", "001")
    if not re.fullmatch(r"[0-9]+", eid):
        raise ValueError("Invalid episode")
    os.environ["VIRAL_PROJECT"] = name
    root = resolve_projects_dir(name)
    ep = root / name / ("episode-" + eid)
    plan_file = ep / "production_plan.json"
    settings = json.loads(plan_file.read_text(encoding="utf-8")) if plan_file.exists() else {}
    os.environ.update(
        VIRAL_EP=str(ep),
        VIRAL_PROJECTS_DIR=str(root),
        VIRAL_LOG_DIR=str(ep / "logs"),
        VIRAL_SERVICES=json.dumps(settings.get("services", {})),
        VIRAL_INTENT=intent,
    )
    return ProductionContext(ep.parent, ep, intent)


def project_dir(name: str) -> Path:
    ctx = current()
    if name != ctx.project.name:
        raise ValueError("Project mismatch")
    return ctx.project


def episode_dir(name: str, number: str | int) -> Path:
    result = project_dir(name) / normalize_episode_id(number)
    if result != current().episode:
        raise ValueError("Episode mismatch")
    return result
