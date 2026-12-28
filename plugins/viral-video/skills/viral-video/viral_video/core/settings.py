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


def image_concurrency() -> int:
    try:
        val = int(os.getenv("VIRAL_IMAGE_CONCURRENCY", "3"))
    except (TypeError, ValueError):
        val = 3
    return max(1, min(8, val))


def gate_profile() -> str:
    raw = os.getenv("VIRAL_GATE_PROFILE", "strict").strip().lower()
    return raw if raw in ("strict", "streamlined") else "strict"


def long_confirm_s() -> float:
    return float(os.getenv("VIRAL_LONG_CONFIRM_S", "600"))


def narrator_speech_rate() -> float:
    try:
        return float(os.getenv("VIRAL_NARRATOR_SPEECH_RATE", "1.2"))
    except (TypeError, ValueError):
        return 1.2


# Bailian (bl 2.27.0 live catalog verified)
def bl_model() -> str:
    return os.getenv("VIRAL_BL_MODEL", "happywan") or "happywan"


def bl_happywan_prime_model() -> str:
    return os.getenv("VIRAL_BL_PRIME_MODEL", "happywan-prime") or "happywan-prime"


def bl_wan_video_model() -> str:
    return os.getenv("VIRAL_BL_WAN_MODEL", "wan3.0-video") or "wan3.0-video"


def bl_image_model() -> str:
    return os.getenv("VIRAL_BL_IMAGE_MODEL", "qwen-image-3.0") or "qwen-image-3.0"


def bl_tts_model() -> str:
    return os.getenv("VIRAL_BL_TTS_MODEL", "qwen-audio-3.1-tts-flash") or "qwen-audio-3.1-tts-flash"


def bl_cosyvoice_model() -> str:
    return os.getenv("VIRAL_COSYVOICE_MODEL", "cosyvoice-v3.5-flash") or "cosyvoice-v3.5-flash"


def bl_asr_model() -> str:
    return os.getenv("VIRAL_BL_ASR_MODEL", "qwen-audio-3.1-asr") or "qwen-audio-3.1-asr"


def bl_omni_model() -> str:
    return os.getenv("VIRAL_REVIEW_OMNI_MODEL", "qwen3.8-omni-flash") or "qwen3.8-omni-flash"


def text_model() -> str:
    return os.getenv("VIRAL_TEXT_MODEL", "qwen4-max") or "qwen4-max"


# Volcengine Ark (arkcli 1.0.106 live catalog & +gen --dry-run verified)
def seedance2_model() -> str:
    return os.getenv("SEEDANCE2_MODEL", "doubao-seedance-2-6-261215") or "doubao-seedance-2-6-261215"


def arkcli_video_model() -> str:
    return (
        os.getenv("VIRAL_ARKCLI_VIDEO_MODEL")
        or os.getenv("SEEDANCE2_MODEL")
        or "doubao-seedance-2-6-261215"
    )


def arkcli_video_fast_model() -> str:
    return os.getenv("VIRAL_ARKCLI_VIDEO_FAST_MODEL", "doubao-seedance-2-6-flash-261215") or "doubao-seedance-2-6-flash-261215"


def arkcli_seedance25_model() -> str:
    return os.getenv("VIRAL_ARKCLI_SEEDANCE25_MODEL", "doubao-seedance-2-5-260628") or "doubao-seedance-2-5-260628"


def arkcli_seedance25_fast_model() -> str:
    return os.getenv("VIRAL_ARKCLI_SEEDANCE25_FAST_MODEL", "doubao-seedance-2-5-flash-261115") or "doubao-seedance-2-5-flash-261115"


def arkcli_image_model() -> str:
    return os.getenv("VIRAL_ARKCLI_IMAGE_MODEL", "doubao-seedream-5-5-261028") or "doubao-seedream-5-5-261028"


def arkcli_tts_model() -> str:
    return os.getenv("VIRAL_ARKCLI_TTS_MODEL", "doubao-seed-tts-2.0") or "doubao-seed-tts-2.0"


def arkcli_chat_model() -> str:
    raw = os.getenv("VIRAL_ARKCLI_CHAT_MODEL")
    return "doubao-seed-2-2-turbo-261215" if raw is None else raw.strip()


# MiniMax (mmx 1.0.31 live CLI verified)
def mmx_video_model() -> str:
    return os.getenv("VIRAL_MMX_VIDEO_MODEL", "MiniMax-H3") or "MiniMax-H3"


def mmx_image_model() -> str:
    return os.getenv("VIRAL_MMX_IMAGE_MODEL", "MiniMax-H3-Image") or "MiniMax-H3-Image"


def mmx_tts_model() -> str:
    return os.getenv("VIRAL_MMX_TTS_MODEL", "speech-2.8-hd") or "speech-2.8-hd"


def mmx_text_model() -> str:
    return os.getenv("VIRAL_MMX_TEXT_MODEL", "MiniMax-M4") or "MiniMax-M4"


# OpenAI (openai 1.66.1 live CLI verified)
def openai_image_model() -> str:
    return os.getenv("VIRAL_OPENAI_IMAGE_MODEL", "").strip()


def openai_text_model() -> str:
    return os.getenv("VIRAL_OPENAI_TEXT_MODEL", "gpt-6.3-astra").strip() or "gpt-6.3-astra"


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
