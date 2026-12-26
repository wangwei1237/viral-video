"""Single source of truth for skill root, user config paths, workspace guards, and runtime defaults."""
from __future__ import annotations

import os
from pathlib import Path

SKILL_ROOT: Path = Path(__file__).resolve().parents[2]


def config_dir() -> Path:
    """Resolve user config directory: VIRAL_CONFIG_DIR > XDG_CONFIG_HOME/viral-video > ~/.config/viral-video."""
    explicit = os.getenv("VIRAL_CONFIG_DIR", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    xdg = os.getenv("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser().resolve() / "viral-video"
    return (Path.home() / ".config/viral-video").resolve()


def safe_workspace_path(path: Path | str) -> Path:
    """Ensure project workspaces never write inside the skill directory or user config directory."""
    resolved = Path(path).resolve()
    if resolved.is_relative_to(SKILL_ROOT) or resolved.is_relative_to(config_dir()):
        raise ValueError("Use a workspace outside the skill and user configuration")
    return resolved


def providers_file() -> Path:
    explicit = os.getenv("VIRAL_PROVIDERS_FILE", "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    return config_dir() / "providers.json"


def preferences_file() -> Path:
    return config_dir() / "preferences.json"


def render_timeout_s() -> int:
    return int(os.getenv("VIRAL_RENDER_TIMEOUT_S", "900"))


def review_timeout_s() -> int:
    try:
        return int(os.getenv("VIRAL_REVIEW_TIMEOUT_S", "300"))
    except (TypeError, ValueError):
        return 300


def render_poll_s() -> int:
    return int(os.getenv("VIRAL_RENDER_POLL_S", "15"))


def max_concurrency() -> int:
    return int(os.getenv("VIRAL_MAX_CONCURRENCY", "4"))


def long_confirm_s() -> float:
    return float(os.getenv("VIRAL_LONG_CONFIRM_S", "600"))


def narrator_speech_rate() -> float:
    try:
        return float(os.getenv("VIRAL_NARRATOR_SPEECH_RATE", "1.2"))
    except (TypeError, ValueError):
        return 1.2


def bl_model() -> str:
    return os.getenv("VIRAL_BL_MODEL", "happywan") or "happywan"


def seedance2_model() -> str:
    return os.getenv("SEEDANCE2_MODEL", "doubao-seedance-2-0-260128") or "doubao-seedance-2-0-260128"


def text_model() -> str:
    return os.getenv("VIRAL_TEXT_MODEL", "qwen-plus") or "qwen-plus"


def default_ratio() -> str | None:
    for key in ("VIRAL_RATIO", "VIRAL_DEFAULT_RATIO"):
        val = os.getenv(key, "").strip()
        if val:
            return val
    return None


def default_resolution() -> str | None:
    for key in ("VIRAL_RESOLUTION", "VIRAL_DEFAULT_RESOLUTION"):
        val = os.getenv(key, "").strip()
        if val:
            return val
    return None


def auto_viewer() -> bool:
    """Auto-refresh episode viewer.html at visual milestones unless VIRAL_AUTO_VIEWER is false/0."""
    raw = os.getenv("VIRAL_AUTO_VIEWER", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")
