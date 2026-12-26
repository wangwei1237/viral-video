"""Pure declarative model profiles, capabilities, and provider-qualified alias resolution.

Sub-tier 3.3 leaf rules:
- Zero file I/O, zero subprocesses, zero network calls.
- Zero upward imports into `adapters.*` or `adapters.providers.*`.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from viral_video.core import settings

STANDARD_VIDEO_KINDS = ("t2v", "i2v", "r2v")
STANDARD_VIDEO_RATIOS = ("9:16", "16:9", "1:1", "4:3", "3:4", "21:9")
STANDARD_VIDEO_RESOLUTIONS = ("480P", "720P", "1080P")
DEFAULT_COMPAT_POLICY = "local compatibility profile, verify remote support"

PROVIDER_ALIASES: dict[str, str] = {
    "dashscope": "bailian",
    "aliyun": "bailian",
    "ark": "volc_ark",
    "volcengine": "volc_ark",
    "external": "command",
}

ALIASES: dict[str, str] = {
    "bl": "happywan",
    "happyhorse": "happywan",
    "wan": "wan27",
    "dashscope_wan27": "wan27",
    "seedance": "seedance2",
    "bailian:happywan": "happywan",
    "bailian:happyhorse": "happywan",
    "bailian:wan27": "wan27",
    "bailian:wan": "wan27",
    "bailian:cosyvoice": "cosyvoice",
    "bailian:qwen_tts": "qwen_tts",
    "bailian:omni": "omni",
    "bailian:qwen": "qwen",
    "bailian:image": "bailian_image",
    "bailian:bailian_image": "bailian_image",
    "volc_ark:seedance2": "seedance2",
    "volc_ark:seedance": "seedance2",
    "openai:image": "openai",
    "openai:gpt-image-1": "openai",
}

DEFAULTS: dict[str, str] = {
    "image": "openai",
    "edit": "openai",
    "video": "auto",
    "speech": "cosyvoice",
    "continuity": "agent",
    "review": "agent",
}


@dataclass(frozen=True)
class ModelProfile:
    key: str
    provider: str
    transport: str
    capabilities: tuple[str, ...]
    kinds: tuple[str, ...] = ()
    features: tuple[str, ...] = ()
    seconds: tuple[int, int] | None = None
    ratios: tuple[str, ...] = ()
    resolutions: tuple[str, ...] = ()
    voice_mode: str = "separate"
    tools: tuple[str, ...] = ()
    keys: tuple[str, ...] = ()
    policy: str | None = None
    default_model: str = ""
    kind_models: tuple[tuple[str, str], ...] = ()
    command: tuple[str, ...] = ()
    async_collect: bool = False
    timeout: int | None = None
    unverified: tuple[str, ...] = ()


BUILTIN_MODELS: dict[str, ModelProfile] = {
    "happywan": ModelProfile(
        key="happywan",
        provider="bailian",
        transport="bl_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=("video_ref", "local_video", "audio_ref", "multi_voice"),
        seconds=(2, 45),
        ratios=STANDARD_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        tools=("bl",),
        policy=DEFAULT_COMPAT_POLICY,
    ),
    "wan27": ModelProfile(
        key="wan27",
        provider="bailian",
        transport="dashscope_http",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=("audio_ref", "first_frame", "negative_prompt"),
        seconds=(2, 15),
        ratios=STANDARD_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        tools=("bl",),
        keys=("DASHSCOPE_API_KEY", "BAILIAN_API_KEY"),
        policy=DEFAULT_COMPAT_POLICY,
        kind_models=(
            ("t2v", "wan2.7-t2v-2026-04-25"),
            ("i2v", "wan2.7-i2v-2026-04-25"),
            ("r2v", "wan2.7-r2v"),
        ),
    ),
    "seedance2": ModelProfile(
        key="seedance2",
        provider="volc_ark",
        transport="ark_http",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=("video_ref", "audio_ref", "multi_voice", "remote", "first_frame"),
        seconds=(2, 15),
        ratios=STANDARD_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        voice_mode="media",
        keys=("ARK_API_KEY", "VOLCENGINE_API_KEY"),
        policy=DEFAULT_COMPAT_POLICY,
    ),
    "openai": ModelProfile(
        key="openai",
        provider="openai",
        transport="openai_cli",
        capabilities=("image", "edit"),
        tools=("openai",),
    ),
    "cosyvoice": ModelProfile(
        key="cosyvoice",
        provider="bailian",
        transport="bl_cli",
        capabilities=("speech",),
        tools=("bl",),
        default_model="cosyvoice-v3-flash",
    ),
    "qwen_tts": ModelProfile(
        key="qwen_tts",
        provider="bailian",
        transport="dashscope_http",
        capabilities=("speech",),
        tools=("ffmpeg",),
        keys=("DASHSCOPE_API_KEY", "BAILIAN_API_KEY"),
        default_model="qwen-tts-flash",
    ),
    "omni": ModelProfile(
        key="omni",
        provider="bailian",
        transport="bl_cli",
        capabilities=("review",),
        tools=("bl",),
    ),
    "qwen": ModelProfile(
        key="qwen",
        provider="bailian",
        transport="bl_cli",
        capabilities=("continuity", "text"),
        tools=("bl",),
    ),
    "bailian_image": ModelProfile(
        key="bailian_image",
        provider="bailian",
        transport="bl_cli",
        capabilities=("image",),
        tools=("bl",),
    ),
}

_RESERVED_NAMES = frozenset(
    {
        *BUILTIN_MODELS.keys(),
        *(k for k in ALIASES if ":" not in k),
        "auto",
        "agent",
        "bailian",
        "volc_ark",
        "command",
    }
)


def normalize_identifier(raw: str, external_keys: set[str] | frozenset[str] = frozenset()) -> str:
    token = raw.strip()
    if token in ALIASES:
        return ALIASES[token]
    for sep in (":", "/"):
        if sep in token:
            prov_raw, model_raw = token.split(sep, 1)
            prov = PROVIDER_ALIASES.get(prov_raw.strip(), prov_raw.strip())
            qualified = f"{prov}:{model_raw.strip()}"
            if qualified in ALIASES:
                return ALIASES[qualified]
            if prov == "command" and model_raw.strip() in external_keys:
                return model_raw.strip()
            candidate = ALIASES.get(model_raw.strip(), model_raw.strip())
            prof = BUILTIN_MODELS.get(candidate)
            if prof and prof.provider == prov:
                return candidate
    return token


def parse_external_profiles(raw_config: Mapping[str, Any]) -> dict[str, ModelProfile]:
    entries = raw_config.get("adapters", {}) if isinstance(raw_config, Mapping) else {}
    out: dict[str, ModelProfile] = {}
    for name, item in entries.items():
        if name in _RESERVED_NAMES or not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", str(name)):
            raise ValueError("Reserved or invalid adapter name " + str(name))
        caps = tuple(str(c) for c in item["capabilities"])
        if item.get("async") and "collect" not in caps:
            raise ValueError("Async provider requires collect")
        cmd = item["command"]
        if not isinstance(cmd, list) or not cmd or not Path(cmd[0]).is_absolute():
            raise ValueError("Use absolute executable argv for " + str(name))
        seconds_raw = item.get("seconds")
        seconds = (int(seconds_raw[0]), int(seconds_raw[1])) if isinstance(seconds_raw, (list, tuple)) and len(seconds_raw) == 2 else None
        unverified: tuple[str, ...] = ()
        if "video" in caps:
            unverified = tuple(k for k in ("ratios", "resolutions", "kinds", "seconds") if k not in item)
        out[name] = ModelProfile(
            key=name,
            provider="command",
            transport="subprocess",
            capabilities=caps,
            kinds=tuple(str(x) for x in item.get("kinds", ())),
            features=tuple(str(x) for x in item.get("features", ())),
            seconds=seconds,
            ratios=tuple(str(x) for x in item.get("ratios", ())),
            resolutions=tuple(str(x) for x in item.get("resolutions", ())),
            voice_mode=str(item.get("voice_mode", "separate")),
            tools=tuple(str(x) for x in item.get("tools", ())),
            keys=tuple(str(x) for x in item.get("keys", ())),
            policy=str(item["policy"]) if item.get("policy") else None,
            default_model=str(item.get("model", name)),
            command=tuple(str(x) for x in cmd),
            async_collect=bool(item.get("async", False)),
            timeout=int(item["timeout"]) if item.get("timeout") is not None else None,
            unverified=unverified,
        )
    return out


def all_profiles(raw_config: Mapping[str, Any]) -> dict[str, ModelProfile]:
    return {**BUILTIN_MODELS, **parse_external_profiles(raw_config)}


def stage_default(stage: str, raw_config: Mapping[str, Any]) -> str:
    configured = (raw_config.get("defaults") or {}).get(stage) if isinstance(raw_config, Mapping) else None
    if configured:
        return str(configured)
    if stage == "speech" and os.getenv("VIRAL_NARRATOR_TTS_MODEL", "").startswith("qwen"):
        return "qwen_tts"
    return DEFAULTS.get(stage, "auto")


def narration_options(profile_key: str) -> dict[str, Any]:
    default_model = (
        "qwen-tts-flash"
        if profile_key == "qwen_tts"
        else ("cosyvoice-v3-flash" if profile_key == "cosyvoice" else "")
    )
    return dict(
        voice=os.getenv("VIRAL_NARRATOR_VOICE", "longanyang" if profile_key == "cosyvoice" else "default"),
        rate=settings.narrator_speech_rate(),
        model=os.getenv("VIRAL_NARRATOR_TTS_MODEL", default_model),
    )


def effective_model_id(profile: ModelProfile, kind: str = "") -> str:
    if profile.key == "happywan":
        return settings.bl_model()
    if profile.key == "seedance2":
        return settings.seedance2_model()
    if profile.key == "qwen":
        return settings.text_model()
    if profile.kind_models and kind:
        by_kind = dict(profile.kind_models)
        if kind not in by_kind:
            raise KeyError(kind)
        return by_kind[kind]
    return profile.default_model or profile.key


def fingerprint_dict(profile: ModelProfile) -> dict[str, Any]:
    """Credential-free canonical structure hashed into frozen `adapter_revision`."""
    return {
        "key": profile.key,
        "provider": profile.provider,
        "transport": profile.transport,
        "capabilities": list(profile.capabilities),
        "kinds": list(profile.kinds),
        "features": list(profile.features),
        "seconds": list(profile.seconds) if profile.seconds else None,
        "ratios": list(profile.ratios),
        "resolutions": list(profile.resolutions),
        "voice_mode": profile.voice_mode,
        "default_model": profile.default_model,
        "kind_models": [list(pair) for pair in profile.kind_models],
        "command": list(profile.command),
        "async": profile.async_collect,
        "timeout": profile.timeout,
    }


def public_descriptor(profile: ModelProfile, *, missing: list[str]) -> dict[str, Any]:
    row: dict[str, Any] = {
        "provider": profile.provider,
        "transport": profile.transport,
        "capabilities": list(profile.capabilities),
        "ready": not missing,
        "missing": list(missing),
    }
    if profile.seconds is not None:
        row["seconds"] = [profile.seconds[0], profile.seconds[1]]
    if profile.features:
        row["features"] = list(profile.features)
    if profile.kinds:
        row["kinds"] = list(profile.kinds)
    if profile.ratios:
        row["ratios"] = list(profile.ratios)
    if profile.resolutions:
        row["resolutions"] = list(profile.resolutions)
    if profile.policy:
        row["policy"] = profile.policy
    if profile.voice_mode != "separate":
        row["voice_mode"] = profile.voice_mode
    if profile.async_collect:
        row["async"] = True
    if profile.timeout is not None:
        row["timeout"] = profile.timeout
    if "video" in profile.capabilities:
        row["unverified"] = list(profile.unverified)
    return row
