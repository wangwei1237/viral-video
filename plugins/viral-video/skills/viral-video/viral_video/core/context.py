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


_CREATIVE_STAGES = ("creative", "script", "storyboard")
_ENV_STAGE_MAP = (
    ("creative", "VIRAL_CREATIVE_MODEL"),
    ("script", "VIRAL_SCRIPT_MODEL"),
    ("storyboard", "VIRAL_STORYBOARD_MODEL"),
    ("video", "VIRAL_VIDEO_MODEL"),
    ("image", "VIRAL_IMAGE_MODEL"),
    ("edit", "VIRAL_EDIT_MODEL"),
    ("speech", "VIRAL_SPEECH_MODEL"),
    ("review", "VIRAL_REVIEW_MODEL"),
    ("continuity", "VIRAL_CONTINUITY_MODEL"),
    ("text", "VIRAL_TEXT_MODEL_OVERRIDE"),
    ("search", "VIRAL_SEARCH_MODEL"),
)


def _read_json_dict(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _norm_ws(text: str) -> str:
    return " ".join(text.split()).lower()


def sync_routing_env(ctx: ProductionContext) -> dict:
    """Compute layered routing env vars separating verified user overrides from project fallbacks.

    Strict priority (resolved downstream by `adapters.router`):
      1. CLI `--provider`/`--model` or request-level explicit arg
      2. Env vars (`VIRAL_*_MODEL`) & verified `user_overrides` (backed by an exact quote in `initialPrompt.md`)
      3. User global config (`providers.json` `defaults`)
      4. Project fallbacks (`production_plan.json` `services`/`video`, legacy `creative_plan.json` `creative_models`)
      5. Built-in defaults (`catalog.DEFAULTS`)
    """
    prompt_file = ctx.project / "initialPrompt.md"
    prompt_norm = _norm_ws(prompt_file.read_text(encoding="utf-8")) if prompt_file.is_file() else ""

    plan_cfg = _read_json_dict(ctx.plan_path)
    prod_cfg = _read_json_dict(ctx.episode / "production_plan.json")

    user_overrides: dict[str, dict[str, str]] = {}
    rejected_overrides: list[str] = []

    raw_user_overrides: dict[str, object] = {}
    for src_cfg in (plan_cfg, prod_cfg):
        uo = src_cfg.get("user_overrides")
        if isinstance(uo, dict):
            raw_user_overrides.update(uo)

    for stage_raw, entry in raw_user_overrides.items():
        stage = str(stage_raw).strip()
        if not stage:
            continue
        if not isinstance(entry, dict):
            rejected_overrides.append(
                f"Rejected user_overrides.{stage}: must be an object {{\"model\": \"...\", \"quote\": \"...\"}} citing initialPrompt.md"
            )
            continue
        target = str(entry.get("model") or entry.get("provider") or "").strip()
        quote = str(entry.get("quote") or "").strip()
        if not target:
            rejected_overrides.append(f"Rejected user_overrides.{stage}: missing non-empty 'model'")
            continue
        if len(quote) < 2:
            rejected_overrides.append(
                f"Rejected user_overrides.{stage}: missing 'quote' from initialPrompt.md proving the user requested '{target}'"
            )
            continue
        if not prompt_norm or _norm_ws(quote) not in prompt_norm:
            rejected_overrides.append(
                f"Rejected user_overrides.{stage}: quote {quote!r} was not found in initialPrompt.md"
            )
            continue
        user_overrides[stage] = {"target": target, "source": "user_prompt", "quote": quote}

    writing_env = os.environ.get("VIRAL_WRITING_MODEL", "").strip()
    if writing_env:
        for stg in _CREATIVE_STAGES:
            user_overrides[stg] = {"target": writing_env, "source": "env"}
    for stg, env_key in _ENV_STAGE_MAP:
        val = os.environ.get(env_key, "").strip()
        if val:
            user_overrides[stg] = {"target": val, "source": "env"}

    project_fallbacks: dict[str, str] = {}
    cm = plan_cfg.get("creative_models")
    if isinstance(cm, str) and cm.strip():
        for stg in _CREATIVE_STAGES:
            project_fallbacks[stg] = cm.strip()
    elif isinstance(cm, dict):
        for k, v in cm.items():
            if isinstance(v, str) and v.strip():
                project_fallbacks[str(k)] = v.strip()

    services = prod_cfg.get("services")
    if isinstance(services, dict):
        for k, v in services.items():
            if isinstance(v, str) and v.strip():
                project_fallbacks[str(k)] = v.strip()

    proj_video = prod_cfg.get("video")
    if isinstance(proj_video, str) and proj_video.strip():
        project_fallbacks["video"] = proj_video.strip()

    os.environ["VIRAL_USER_OVERRIDES"] = json.dumps(user_overrides, ensure_ascii=False)
    os.environ["VIRAL_PROJECT_FALLBACKS"] = json.dumps(project_fallbacks, ensure_ascii=False)
    os.environ["VIRAL_REJECTED_OVERRIDES"] = json.dumps(rejected_overrides, ensure_ascii=False)
    os.environ["VIRAL_SERVICES"] = json.dumps(project_fallbacks, ensure_ascii=False)
    return {
        "user_overrides": user_overrides,
        "project_fallbacks": project_fallbacks,
        "rejected_overrides": rejected_overrides,
    }


def bind(name: str, intent: str = "production") -> ProductionContext:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError("Invalid project id")
    eid = os.environ.setdefault("VIRAL_EPISODE", "001")
    if not re.fullmatch(r"[0-9]+", eid):
        raise ValueError("Invalid episode")
    os.environ["VIRAL_PROJECT"] = name
    root = resolve_projects_dir(name)
    ep = root / name / ("episode-" + eid)
    ctx = ProductionContext(ep.parent, ep, intent)
    os.environ.update(
        VIRAL_EP=str(ep),
        VIRAL_PROJECTS_DIR=str(root),
        VIRAL_LOG_DIR=str(ep / "logs"),
        VIRAL_INTENT=intent,
    )
    sync_routing_env(ctx)
    return ctx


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
