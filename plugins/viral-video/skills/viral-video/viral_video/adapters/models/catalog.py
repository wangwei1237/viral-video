"""Pure declarative model profiles, limits, version candidates, and provider-qualified alias resolution.

Sub-tier 3.3 leaf rules:
- Zero file I/O, zero subprocesses, zero network calls.
- Zero upward imports into `adapters.*` or `adapters.providers.*`.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from viral_video.core import settings

STANDARD_VIDEO_KINDS = ("t2v", "i2v", "r2v")
STANDARD_VIDEO_RATIOS = ("9:16", "16:9", "1:1", "4:3", "3:4", "21:9")
ADAPTIVE_VIDEO_RATIOS = (*STANDARD_VIDEO_RATIOS, "adaptive")
STANDARD_VIDEO_RESOLUTIONS = ("480P", "720P", "1080P")
UHD_VIDEO_RESOLUTIONS = ("480P", "720P", "1080P", "4K")
FLASH_720P_RESOLUTIONS = ("480P", "720P")
MMX_VIDEO_RESOLUTIONS = ("480P", "720P", "768P", "1080P", "2K")
MMX_HAILUO_RESOLUTIONS = ("720P", "768P", "1080P")
DEFAULT_COMPAT_POLICY = "local compatibility profile, verify remote support"

PROVIDER_ALIASES: dict[str, str] = {
    "dashscope": "bailian",
    "aliyun": "bailian",
    "ark": "volc_ark",
    "arkcli": "volc_ark",
    "volc": "volc_ark",
    "volcengine": "volc_ark",
    "mmx": "minimax",
    "external": "command",
}

ALIASES: dict[str, str] = {
    # Bailian (bl CLI & DashScope HTTP)
    "bl": "happywan",
    "happyhorse": "happywan",
    "happywan-prime": "happywan_prime",
    "wan3": "wan30",
    "wan3.0": "wan30",
    "wan3.0-video": "wan30",
    "wan": "wan27",
    "dashscope_wan27": "wan27",
    "bailian:happywan": "happywan",
    "bailian:happyhorse": "happywan",
    "bailian:happywan_prime": "happywan_prime",
    "bailian:happywan-prime": "happywan_prime",
    "bailian:wan30": "wan30",
    "bailian:wan3": "wan30",
    "bailian:wan3.0-video": "wan30",
    "bailian:wan27": "wan27",
    "bailian:wan": "wan27",
    "bailian:tts": "bailian_tts",
    "bailian:speech": "bailian_tts",
    "bailian:qwen_audio_tts": "bailian_tts",
    "qwen-audio-4-tts": "bailian_tts",
    "qwen-audio-3.1-tts-flash": "bailian_tts",
    "qwen-audio-3.1-tts-plus": "bailian_tts",
    "bailian:qwen-audio-4-tts": "bailian_tts",
    "bailian:qwen-audio-3.1-tts-flash": "bailian_tts",
    "bailian:qwen-audio-3.1-tts-plus": "bailian_tts",
    "bailian:cosyvoice": "cosyvoice",
    "cosyvoice-v3.5-plus": "cosyvoice",
    "cosyvoice-v3.5-flash": "cosyvoice",
    "cosyvoice-v3-flash": "cosyvoice",
    "bailian:cosyvoice-v3.5-plus": "cosyvoice",
    "bailian:cosyvoice-v3.5-flash": "cosyvoice",
    "bailian:cosyvoice-v3-flash": "cosyvoice",
    "bailian:qwen_tts": "qwen_tts",
    "bailian:asr": "bailian_asr",
    "bailian:omni": "omni",
    "bailian:review": "omni",
    "bailian:qwen": "qwen",
    "bailian:text": "qwen",
    "bailian:chat": "qwen",
    "bailian:creative": "qwen",
    "bailian:script": "qwen",
    "bailian:storyboard": "qwen",
    "qwen4-max": "qwen",
    "qwen3.8-max": "qwen",
    "bailian:qwen4-max": "qwen",
    "bailian:qwen3.8-max": "qwen",
    "bailian:image": "bailian_image",
    "bailian:edit": "bailian_image",
    "bailian:qwen_image": "bailian_image",
    "bailian:bailian_image": "bailian_image",
    "qwen-image-3.5": "bailian_image",
    "qwen-image-3.0": "bailian_image",
    "bailian:qwen-image-3.5": "bailian_image",
    "bailian:qwen-image-3.0": "bailian_image",
    # Volcengine Ark (arkcli & Ark v3 HTTP: Seedance 2.6 & Seedance 2.5)
    "seedance": "seedance2",
    "volc_ark:seedance2": "seedance2",
    "volc_ark:seedance": "seedance2",
    "volc_ark:http": "seedance2",
    "arkcli": "arkcli_video",
    "seedance26": "arkcli_video",
    "seedance2.6": "arkcli_video",
    "seedance-2.6": "arkcli_video",
    "doubao-seedance-2-6": "arkcli_video",
    "volc_ark:arkcli": "arkcli_video",
    "volc_ark:arkcli_video": "arkcli_video",
    "volc_ark:video": "arkcli_video",
    "volc_ark:seedance26": "arkcli_video",
    "volc_ark:seedance2.6": "arkcli_video",
    "volc_ark:seedance-2.6": "arkcli_video",
    "seedance26_fast": "arkcli_video_fast",
    "seedance2.6-flash": "arkcli_video_fast",
    "seedance-2.6-flash": "arkcli_video_fast",
    "doubao-seedance-2-6-flash": "arkcli_video_fast",
    "volc_ark:video_fast": "arkcli_video_fast",
    "volc_ark:arkcli_video_fast": "arkcli_video_fast",
    "volc_ark:seedance_fast": "arkcli_video_fast",
    "volc_ark:seedance26_fast": "arkcli_video_fast",
    "volc_ark:seedance2.6-flash": "arkcli_video_fast",
    "volc_ark:seedance-2.6-flash": "arkcli_video_fast",
    "seedance2.5": "seedance25",
    "seedance-2.5": "seedance25",
    "doubao-seedance-2-5": "seedance25",
    "volc_ark:seedance25": "seedance25",
    "volc_ark:seedance2.5": "seedance25",
    "volc_ark:seedance-2.5": "seedance25",
    "seedance2.5-flash": "seedance25_fast",
    "seedance-2.5-flash": "seedance25_fast",
    "doubao-seedance-2-5-flash": "seedance25_fast",
    "volc_ark:seedance25_fast": "seedance25_fast",
    "volc_ark:seedance2.5-flash": "seedance25_fast",
    "volc_ark:seedance-2.5-flash": "seedance25_fast",
    "volc_ark:image": "arkcli_image",
    "volc_ark:edit": "arkcli_image",
    "volc_ark:seedream": "arkcli_image",
    "volc_ark:seedream5.5": "arkcli_image",
    "volc_ark:seedream5.0": "arkcli_image",
    "volc_ark:arkcli_image": "arkcli_image",
    "volc_ark:speech": "arkcli_speech",
    "volc_ark:tts": "arkcli_speech",
    "volc_ark:audio": "arkcli_speech",
    "volc_ark:arkcli_speech": "arkcli_speech",
    "volc_ark:text": "arkcli_chat",
    "volc_ark:chat": "arkcli_chat",
    "volc_ark:continuity": "arkcli_chat",
    "volc_ark:creative": "arkcli_chat",
    "volc_ark:script": "arkcli_chat",
    "volc_ark:storyboard": "arkcli_chat",
    "volc_ark:search": "arkcli_chat",
    "volc_ark:arkcli_chat": "arkcli_chat",
    "doubao-seed-2-2-turbo-261215": "arkcli_chat",
    "doubao-seed-2-2-turbo": "arkcli_chat",
    "doubao-seed-2-1-pro-260915": "arkcli_chat",
    "doubao-seed-2-1-pro": "arkcli_chat",
    "volc_ark:doubao-seed-2-2-turbo-261215": "arkcli_chat",
    "volc_ark:doubao-seed-2-1-pro-260915": "arkcli_chat",
    "volc_ark:review": "arkcli_review",
    "volc_ark:arkcli_review": "arkcli_review",
    # MiniMax (mmx CLI)
    "mmx": "mmx_video",
    "minimax": "mmx_video",
    "h3": "mmx_video",
    "hailuo": "mmx_hailuo",
    "minimax:video": "mmx_video",
    "minimax:h3": "mmx_video",
    "minimax:mmx_video": "mmx_video",
    "minimax:hailuo": "mmx_hailuo",
    "minimax:mmx_hailuo": "mmx_hailuo",
    "minimax:image": "mmx_image",
    "minimax:edit": "mmx_image",
    "minimax:h3_image": "mmx_image",
    "minimax:mmx_image": "mmx_image",
    "minimax:speech": "mmx_speech",
    "minimax:tts": "mmx_speech",
    "minimax:mmx_speech": "mmx_speech",
    "minimax:text": "mmx_text",
    "minimax:chat": "mmx_text",
    "minimax:creative": "mmx_text",
    "minimax:script": "mmx_text",
    "minimax:storyboard": "mmx_text",
    "minimax:m4": "mmx_text",
    "minimax:m3": "mmx_text",
    "minimax:continuity": "mmx_text",
    "minimax:mmx_text": "mmx_text",
    "MiniMax-M4": "mmx_text",
    "minimax-m4": "mmx_text",
    "MiniMax-M3.1-Flash": "mmx_text",
    "minimax-m3.1-flash": "mmx_text",
    "minimax:MiniMax-M4": "mmx_text",
    "minimax:MiniMax-M3.1-Flash": "mmx_text",
    "minimax:asr": "mmx_asr",
    "minimax:mmx_asr": "mmx_asr",
    "minimax:search": "mmx_search",
    "minimax:mmx_search": "mmx_search",
    # OpenAI (openai CLI)
    "openai:image": "openai",
    "openai:edit": "openai",
    "openai:gpt-image-2.6": "openai",
    "openai:gpt-image-2.5": "openai",
    "openai:gpt-image-1": "openai",
    "openai:text": "openai_text",
    "openai:chat": "openai_text",
    "openai:responses": "openai_text",
    "openai:continuity": "openai_text",
    "openai:creative": "openai_text",
    "openai:script": "openai_text",
    "openai:storyboard": "openai_text",
    "openai:gpt": "openai_text",
    "openai:openai_text": "openai_text",
    "gpt-6.3-astra": "openai_text",
    "gpt-6.2-sol": "openai_text",
    "openai:gpt-6.3-astra": "openai_text",
    "openai:gpt-6.2-sol": "openai_text",
}

CREATIVE_STAGES: frozenset[str] = frozenset({"creative", "script", "storyboard"})
ROUTED_STAGES: tuple[str, ...] = (
    "creative",
    "script",
    "storyboard",
    "image",
    "edit",
    "video",
    "speech",
    "review",
    "continuity",
    "text",
    "search",
)
TEXT_COMPAT_STAGES: frozenset[str] = frozenset({"text", "continuity", *CREATIVE_STAGES})
TEXT_PROVIDER_PROFILES: dict[str, str] = {
    "openai": "openai_text",
    "bailian": "qwen",
    "volc_ark": "arkcli_chat",
    "minimax": "mmx_text",
}

DEFAULTS: dict[str, str] = {
    "image": "openai",
    "edit": "openai",
    "video": "auto",
    "speech": "bailian_tts",
    "text": "agent",
    "creative": "agent",
    "script": "agent",
    "storyboard": "agent",
    "continuity": "agent",
    "review": "agent",
}


@dataclass(frozen=True)
class ModelLimits:
    images: int | None = None
    videos: int | None = None
    audios: int | None = None
    audio_seconds: float | None = None
    video_seconds: float | None = None
    image_mb: float | None = None
    video_mb: float | None = None
    audio_mb: float | None = None
    pair_voice: bool = False
    requires_visual: bool = False
    exclusive_last_frame: bool = False

    def to_dict(self) -> dict[str, int | float | bool]:
        out: dict[str, int | float | bool] = {}
        for name in (
            "images",
            "videos",
            "audios",
            "audio_seconds",
            "video_seconds",
            "image_mb",
            "video_mb",
            "audio_mb",
        ):
            val = getattr(self, name)
            if val is not None:
                out[name] = val
        for flag in ("pair_voice", "requires_visual", "exclusive_last_frame"):
            if getattr(self, flag):
                out[flag] = True
        return out


BL_VIDEO_LIMITS = ModelLimits(
    images=50,
    videos=10,
    audios=10,
    video_seconds=45,
    audio_seconds=45,
    pair_voice=True,
)
WAN30_LIMITS = ModelLimits(
    images=10,
    videos=5,
    audios=5,
    video_seconds=15,
    audio_seconds=15,
    image_mb=20,
    video_mb=100,
    audio_mb=15,
    pair_voice=True,
)
WAN27_LIMITS = ModelLimits(
    videos=0,
    audios=1,
    requires_visual=True,
)
ARK_VIDEO_LIMITS = ModelLimits(
    images=30,
    videos=10,
    audios=10,
    audio_mb=15,
    video_seconds=30,
    audio_seconds=30,
)
ARK_FAST_LIMITS = ModelLimits(
    images=10,
    videos=5,
    audios=5,
    audio_mb=15,
    video_seconds=30,
    audio_seconds=30,
)
MMX_H3_LIMITS = ModelLimits(
    images=9,
    videos=3,
    audios=3,
    image_mb=30,
    video_mb=50,
    audio_mb=15,
    requires_visual=True,
    exclusive_last_frame=True,
)
MMX_HAILUO_LIMITS = ModelLimits(
    videos=0,
    audios=0,
)
MMX_IMAGE_LIMITS = ModelLimits(
    images=16,
)
BL_IMAGE_LIMITS = ModelLimits(
    images=10,
)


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
    candidates: tuple[str, ...] = ()
    kind_models: tuple[tuple[str, str], ...] = ()
    command: tuple[str, ...] = ()
    async_collect: bool = False
    timeout: int | None = None
    unverified: tuple[str, ...] = ()
    limits: ModelLimits = field(default_factory=ModelLimits)


BUILTIN_MODELS: dict[str, ModelProfile] = {
    # --- Video Generation: Alibaba Cloud Bailian ---
    "happywan": ModelProfile(
        key="happywan",
        provider="bailian",
        transport="bl_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
        ),
        seconds=(2, 45),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        tools=("bl",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="happywan",
        candidates=("happywan", "happywan-prime"),
        limits=BL_VIDEO_LIMITS,
    ),
    "happywan_prime": ModelProfile(
        key="happywan_prime",
        provider="bailian",
        transport="bl_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
        ),
        seconds=(2, 45),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=UHD_VIDEO_RESOLUTIONS,
        tools=("bl",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="happywan-prime",
        candidates=("happywan-prime", "happywan"),
        limits=BL_VIDEO_LIMITS,
    ),
    "wan30": ModelProfile(
        key="wan30",
        provider="bailian",
        transport="bl_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "negative_prompt",
            "video_edit",
            "video_extend",
        ),
        seconds=(2, 30),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        tools=("bl",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="wan3.0-video",
        candidates=("wan3.0-video", "wan3.0-video-prime"),
        limits=WAN30_LIMITS,
    ),
    "wan27": ModelProfile(
        key="wan27",
        provider="bailian",
        transport="dashscope_http",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=("audio_ref", "remote", "first_frame", "negative_prompt"),
        seconds=(2, 15),
        ratios=STANDARD_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        tools=("bl",),
        keys=("DASHSCOPE_API_KEY", "BAILIAN_API_KEY"),
        policy=DEFAULT_COMPAT_POLICY,
        candidates=("wan2.7-r2v", "wan2.7-i2v-2026-04-25"),
        kind_models=(
            ("t2v", "wan2.7-t2v-2026-04-25"),
            ("i2v", "wan2.7-i2v-2026-04-25"),
            ("r2v", "wan2.7-r2v"),
        ),
        limits=WAN27_LIMITS,
    ),
    # --- Video Generation: Volcengine Ark (Seedance 2.6 & Seedance 2.5) ---
    "arkcli_video": ModelProfile(
        key="arkcli_video",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "audio_only_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
            "draft",
        ),
        seconds=(4, 30),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=UHD_VIDEO_RESOLUTIONS,
        voice_mode="media",
        tools=("arkcli",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="doubao-seedance-2-6-261215",
        candidates=("doubao-seedance-2-6-261215", "doubao-seedance-2-5-260628"),
        limits=ARK_VIDEO_LIMITS,
    ),
    "arkcli_video_fast": ModelProfile(
        key="arkcli_video_fast",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "audio_only_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
        ),
        seconds=(4, 30),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=STANDARD_VIDEO_RESOLUTIONS,
        voice_mode="media",
        tools=("arkcli",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="doubao-seedance-2-6-flash-261215",
        candidates=("doubao-seedance-2-6-flash-261215", "doubao-seedance-2-5-flash-261115"),
        limits=ARK_FAST_LIMITS,
    ),
    "seedance25": ModelProfile(
        key="seedance25",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "audio_only_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
            "draft",
        ),
        seconds=(4, 30),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=UHD_VIDEO_RESOLUTIONS,
        voice_mode="media",
        tools=("arkcli",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="doubao-seedance-2-5-260628",
        candidates=("doubao-seedance-2-5-260628", "doubao-seedance-2-6-261215"),
        limits=ARK_VIDEO_LIMITS,
    ),
    "seedance25_fast": ModelProfile(
        key="seedance25_fast",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "audio_only_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
        ),
        seconds=(4, 30),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=FLASH_720P_RESOLUTIONS,
        voice_mode="media",
        tools=("arkcli",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="doubao-seedance-2-5-flash-261115",
        candidates=("doubao-seedance-2-5-flash-261115", "doubao-seedance-2-0-fast-260128"),
        limits=ARK_FAST_LIMITS,
    ),
    "seedance2": ModelProfile(
        key="seedance2",
        provider="volc_ark",
        transport="ark_http",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "remote",
            "audio_ref",
            "audio_only_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
            "return_last_frame",
            "video_edit",
            "video_extend",
            "draft",
        ),
        seconds=(4, 30),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=UHD_VIDEO_RESOLUTIONS,
        voice_mode="media",
        keys=("ARK_API_KEY", "VOLCENGINE_API_KEY"),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="doubao-seedance-2-6-261215",
        candidates=("doubao-seedance-2-6-261215", "doubao-seedance-2-5-260628"),
        limits=ARK_VIDEO_LIMITS,
    ),
    # --- Video Generation: MiniMax ---
    "mmx_video": ModelProfile(
        key="mmx_video",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("video",),
        kinds=STANDARD_VIDEO_KINDS,
        features=(
            "video_ref",
            "local_video",
            "remote",
            "audio_ref",
            "multi_voice",
            "first_frame",
            "last_frame",
        ),
        seconds=(4, 15),
        ratios=ADAPTIVE_VIDEO_RATIOS,
        resolutions=MMX_VIDEO_RESOLUTIONS,
        voice_mode="media",
        tools=("mmx",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="MiniMax-H3",
        candidates=("MiniMax-H3", "MiniMax-Hailuo-2.3"),
        limits=MMX_H3_LIMITS,
    ),
    "mmx_hailuo": ModelProfile(
        key="mmx_hailuo",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("video",),
        kinds=("t2v", "i2v"),
        features=("first_frame", "remote"),
        seconds=(5, 6),
        ratios=STANDARD_VIDEO_RATIOS,
        resolutions=MMX_HAILUO_RESOLUTIONS,
        tools=("mmx",),
        policy=DEFAULT_COMPAT_POLICY,
        default_model="MiniMax-Hailuo-2.3",
        candidates=("MiniMax-Hailuo-2.3", "MiniMax-Hailuo-2.3-Fast"),
        limits=MMX_HAILUO_LIMITS,
    ),
    # --- Image Generation & Editing ---
    "openai": ModelProfile(
        key="openai",
        provider="openai",
        transport="openai_cli",
        capabilities=("image", "edit"),
        tools=("openai",),
        candidates=("gpt-image-2.6-sunburst", "gpt-image-2.5-sunburst"),
    ),
    "bailian_image": ModelProfile(
        key="bailian_image",
        provider="bailian",
        transport="bl_cli",
        capabilities=("image", "edit"),
        tools=("bl",),
        default_model="qwen-image-3.5",
        candidates=("qwen-image-3.5", "qwen-image-3.0"),
        limits=BL_IMAGE_LIMITS,
    ),
    "arkcli_image": ModelProfile(
        key="arkcli_image",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("image", "edit"),
        tools=("arkcli",),
        default_model="doubao-seedream-5-5-261028",
        candidates=("doubao-seedream-5-5-261028", "doubao-seedream-5-0-pro-260628"),
    ),
    "mmx_image": ModelProfile(
        key="mmx_image",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("image", "edit"),
        tools=("mmx",),
        default_model="MiniMax-H3-Image",
        candidates=("MiniMax-H3-Image", "image-01"),
        limits=MMX_IMAGE_LIMITS,
    ),
    # --- Speech / TTS ---
    "cosyvoice": ModelProfile(
        key="cosyvoice",
        provider="bailian",
        transport="bl_cli",
        capabilities=("speech",),
        tools=("bl",),
        default_model="cosyvoice-v3.5-plus",
        candidates=("cosyvoice-v3.5-plus", "cosyvoice-v3.5-flash"),
    ),
    "bailian_tts": ModelProfile(
        key="bailian_tts",
        provider="bailian",
        transport="bl_cli",
        capabilities=("speech",),
        tools=("bl",),
        default_model="qwen-audio-4-tts",
        candidates=("qwen-audio-4-tts", "qwen-audio-3.1-tts-flash"),
    ),
    "qwen_tts": ModelProfile(
        key="qwen_tts",
        provider="bailian",
        transport="dashscope_http",
        capabilities=("speech",),
        tools=("ffmpeg",),
        keys=("DASHSCOPE_API_KEY", "BAILIAN_API_KEY"),
        default_model="qwen3-tts-flash",
        candidates=("qwen3-tts-flash", "qwen-tts-flash"),
    ),
    "arkcli_speech": ModelProfile(
        key="arkcli_speech",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("speech",),
        tools=("arkcli", "ffmpeg"),
        default_model="doubao-seed-tts-2.0",
        candidates=("doubao-seed-tts-2.0", "doubao-seed-audio-1-5-261128"),
    ),
    "mmx_speech": ModelProfile(
        key="mmx_speech",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("speech",),
        tools=("mmx",),
        default_model="speech-2.8-hd",
        candidates=("speech-2.8-hd", "speech-2.6-hd"),
    ),
    # --- Multimodal Video Review ---
    "omni": ModelProfile(
        key="omni",
        provider="bailian",
        transport="bl_cli",
        capabilities=("review",),
        tools=("bl",),
        default_model="qwen3.8-omni-flash",
        candidates=("qwen3.8-omni-flash", "qwen3.5-omni-flash"),
    ),
    "arkcli_review": ModelProfile(
        key="arkcli_review",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("review",),
        tools=("arkcli",),
        default_model="doubao-seed-2-2-turbo-261215",
        candidates=("doubao-seed-2-2-turbo-261215", "doubao-seed-2-1-pro-260915"),
    ),
    # --- Text / Creative / Script / Continuity / ASR / Search ---
    "openai_text": ModelProfile(
        key="openai_text",
        provider="openai",
        transport="openai_cli",
        capabilities=("text", "continuity"),
        tools=("openai",),
        default_model="gpt-6.3-astra",
        candidates=("gpt-6.3-astra", "gpt-6.2-sol"),
    ),
    "qwen": ModelProfile(
        key="qwen",
        provider="bailian",
        transport="bl_cli",
        capabilities=("continuity", "text"),
        tools=("bl",),
        default_model="qwen4-max",
        candidates=("qwen4-max", "qwen3.8-max"),
    ),
    "bailian_asr": ModelProfile(
        key="bailian_asr",
        provider="bailian",
        transport="bl_cli",
        capabilities=("asr",),
        tools=("bl",),
        default_model="qwen-audio-3.1-asr-flash",
        candidates=("qwen-audio-3.1-asr-flash", "fun-asr"),
    ),
    "arkcli_chat": ModelProfile(
        key="arkcli_chat",
        provider="volc_ark",
        transport="ark_cli",
        capabilities=("continuity", "text", "search"),
        tools=("arkcli",),
        default_model="doubao-seed-2-2-turbo-261215",
        candidates=("doubao-seed-2-2-turbo-261215", "doubao-seed-2-1-pro-260915"),
    ),
    "mmx_text": ModelProfile(
        key="mmx_text",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("continuity", "text"),
        tools=("mmx",),
        default_model="MiniMax-M4",
        candidates=("MiniMax-M4", "MiniMax-M3.1-Flash"),
    ),
    "mmx_asr": ModelProfile(
        key="mmx_asr",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("asr",),
        tools=("mmx",),
        default_model="asr-1.0",
        candidates=("asr-1.0",),
    ),
    "mmx_search": ModelProfile(
        key="mmx_search",
        provider="minimax",
        transport="mmx_cli",
        capabilities=("search",),
        tools=("mmx",),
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
        "minimax",
        "command",
    }
)


def capability_for_stage(stage: str) -> str:
    return "text" if stage in CREATIVE_STAGES else stage


def profile_supports_stage(profile: ModelProfile, stage: str) -> bool:
    if stage in profile.capabilities:
        return True
    if stage in CREATIVE_STAGES and "text" in profile.capabilities:
        return True
    return False


def _match_candidate_model(profile: ModelProfile, token: str) -> str | None:
    low = token.strip().lower()
    if not low:
        return None
    for cand in profile.candidates:
        if cand.lower() == low:
            return cand
    if profile.default_model and profile.default_model.lower() == low:
        return profile.default_model
    return None


def split_model_target(
    raw: str,
    external_keys: set[str] | frozenset[str] = frozenset(),
    *,
    stage: str | None = None,
) -> tuple[str, str | None]:
    """Parse a user/config model selector into `(profile_key, explicit_model_override)`.

    Supports:
    - `"agent"` / `"auto"`
    - profile keys & qualified aliases (`"openai:text"`, `"bailian:qwen"`, `"arkcli:chat"`, `"mmx:text"`)
    - bare vendor names on text/creative stages (`"openai"`, `"bailian"`, `"arkcli"`, `"mmx"`)
    - direct concrete model IDs (`"gpt-6.3-astra"`, `"gpt-6.2-sol"`, `"qwen3.8-max"`,
      `"doubao-seed-2-1-pro-260915"`, `"MiniMax-M3.1-Flash"`)
    - qualified custom/live model IDs (`"openai:gpt-6.4-preview"`, `"bailian:qwen4-plus"`)
    """
    token = raw.strip()
    if not token:
        return "", None
    low = token.lower()
    if low in ("agent", "auto"):
        return low, None

    if stage in TEXT_COMPAT_STAGES:
        prov_direct = PROVIDER_ALIASES.get(low, low)
        if prov_direct in TEXT_PROVIDER_PROFILES and token not in external_keys:
            return TEXT_PROVIDER_PROFILES[prov_direct], None

    if stage == "video" and token in BUILTIN_MODELS:
        return token, None
    if stage == "video":
        # A native model identity takes precedence over another profile's candidate list.
        vendor, _, model = token.replace("/", ":", 1).rpartition(":")
        for name, prof in BUILTIN_MODELS.items():
            if "video" not in prof.capabilities or (vendor and PROVIDER_ALIASES.get(vendor, vendor) != prof.provider):
                continue
            for mid in (prof.default_model, *dict(prof.kind_models).values()):
                if mid and mid.lower() == model.lower() and token != name:
                    return name, mid
    if token in ALIASES:
        key = ALIASES[token]
        prof = BUILTIN_MODELS.get(key)
        if prof is not None:
            model_part = token.split(":", 1)[1] if ":" in token else (token.split("/", 1)[1] if "/" in token else token)
            cand = _match_candidate_model(prof, model_part)
            if cand:
                return key, cand
        return key, None

    for sep in (":", "/"):
        if sep in token:
            prov_raw, model_raw = token.split(sep, 1)
            prov_clean = prov_raw.strip()
            model_clean = model_raw.strip()
            prov = PROVIDER_ALIASES.get(prov_clean.lower(), prov_clean.lower())
            qualified = f"{prov}:{model_clean}"
            if qualified in ALIASES:
                key = ALIASES[qualified]
                prof = BUILTIN_MODELS.get(key)
                cand = _match_candidate_model(prof, model_clean) if prof else None
                return key, cand
            if prov == "command" and model_clean in external_keys:
                return model_clean, None
            candidate = ALIASES.get(model_clean, model_clean)
            prof = BUILTIN_MODELS.get(candidate)
            if prof and prof.provider == prov:
                cand = _match_candidate_model(prof, model_clean)
                return candidate, cand
            if stage in TEXT_COMPAT_STAGES and prov in TEXT_PROVIDER_PROFILES and model_clean:
                return TEXT_PROVIDER_PROFILES[prov], model_clean
            return token, None

    for key, prof in BUILTIN_MODELS.items():
        if stage and not profile_supports_stage(prof, stage):
            continue
        cand = _match_candidate_model(prof, token)
        if cand:
            return key, cand

    return normalize_identifier(token, external_keys), None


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
        if not isinstance(cmd, list) or not cmd or not os.path.isabs(str(cmd[0])):
            raise ValueError("Use absolute executable argv for " + str(name))
        seconds_raw = item.get("seconds")
        seconds = (int(seconds_raw[0]), int(seconds_raw[1])) if isinstance(seconds_raw, (list, tuple)) and len(seconds_raw) == 2 else None
        unverified: tuple[str, ...] = ()
        if "video" in caps:
            unverified = tuple(k for k in ("ratios", "resolutions", "kinds", "seconds") if k not in item)
        raw_cands = item.get("candidates") or ()
        raw_limits = item.get("limits") if isinstance(item.get("limits"), Mapping) else {}
        ext_limits = ModelLimits(
            images=int(raw_limits["images"]) if raw_limits.get("images") is not None else None,
            videos=int(raw_limits["videos"]) if raw_limits.get("videos") is not None else None,
            audios=int(raw_limits["audios"]) if raw_limits.get("audios") is not None else None,
            audio_seconds=float(raw_limits["audio_seconds"]) if raw_limits.get("audio_seconds") is not None else None,
            video_seconds=float(raw_limits["video_seconds"]) if raw_limits.get("video_seconds") is not None else None,
            image_mb=float(raw_limits["image_mb"]) if raw_limits.get("image_mb") is not None else None,
            video_mb=float(raw_limits["video_mb"]) if raw_limits.get("video_mb") is not None else None,
            audio_mb=float(raw_limits["audio_mb"]) if raw_limits.get("audio_mb") is not None else None,
            pair_voice=bool(raw_limits.get("pair_voice", False)),
            requires_visual=bool(raw_limits.get("requires_visual", False)),
            exclusive_last_frame=bool(raw_limits.get("exclusive_last_frame", False)),
        )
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
            candidates=tuple(str(x) for x in raw_cands),
            command=tuple(str(x) for x in cmd),
            async_collect=bool(item.get("async", False)),
            timeout=int(item["timeout"]) if item.get("timeout") is not None else None,
            unverified=unverified,
            limits=ext_limits,
        )
    return out


def all_profiles(raw_config: Mapping[str, Any]) -> dict[str, ModelProfile]:
    return {**BUILTIN_MODELS, **parse_external_profiles(raw_config)}


def global_stage_default(stage: str, raw_config: Mapping[str, Any]) -> str | None:
    """Return the user's explicitly configured default for `stage` in `providers.json`, or `None`."""
    defaults_cfg = raw_config.get("defaults") if isinstance(raw_config, Mapping) else None
    if isinstance(defaults_cfg, Mapping):
        configured = defaults_cfg.get(stage)
        if isinstance(configured, str) and configured.strip():
            return configured.strip()
        if stage in CREATIVE_STAGES:
            text_cfg = defaults_cfg.get("text")
            if isinstance(text_cfg, str) and text_cfg.strip():
                return text_cfg.strip()
    return None


def stage_default(stage: str, raw_config: Mapping[str, Any]) -> str:
    configured = global_stage_default(stage, raw_config)
    if configured:
        return configured
    tts_env = os.getenv("VIRAL_NARRATOR_TTS_MODEL", "")
    if stage == "speech":
        if tts_env.startswith("qwen-audio-"):
            return "bailian_tts"
        if tts_env.startswith("cosyvoice"):
            return "cosyvoice"
        if tts_env.startswith("qwen"):
            return "qwen_tts"
    return DEFAULTS.get(stage, "auto")


def _default_bailian_tts_voice(model_id: str) -> str:
    low = (model_id or "").strip().lower()
    if low.startswith("qwen-audio-3.1"):
        return "longanlingxin_v3.1"
    if low.startswith("qwen-audio-3.0"):
        return "longanlingxin"
    return "longanlingxin_v4"


def narration_options(profile_key: str) -> dict[str, Any]:
    default_models = {
        "qwen_tts": "qwen3-tts-flash",
        "bailian_tts": settings.bl_tts_model(),
        "cosyvoice": settings.bl_cosyvoice_model(),
        "arkcli_speech": settings.arkcli_tts_model(),
        "mmx_speech": settings.mmx_tts_model(),
    }
    eff_model = os.getenv("VIRAL_NARRATOR_TTS_MODEL", default_models.get(profile_key, ""))
    default_voices = {
        "cosyvoice": "longanyang",
        "bailian_tts": _default_bailian_tts_voice(eff_model),
        "arkcli_speech": "zh_female_vv_uranus_bigtts",
        "mmx_speech": "English_expressive_narrator",
    }
    return dict(
        voice=os.getenv("VIRAL_NARRATOR_VOICE", default_voices.get(profile_key, "default")),
        rate=settings.narrator_speech_rate(),
        model=eff_model,
    )


def effective_model_id(profile: ModelProfile, kind: str = "") -> str:
    if profile.key == "happywan":
        return settings.bl_model()
    if profile.key == "happywan_prime":
        return settings.bl_happywan_prime_model()
    if profile.key == "wan30":
        return settings.bl_wan_video_model()
    if profile.key == "bailian_image":
        return settings.bl_image_model()
    if profile.key == "bailian_tts":
        return settings.bl_tts_model()
    if profile.key == "cosyvoice":
        return settings.bl_cosyvoice_model()
    if profile.key == "bailian_asr":
        return settings.bl_asr_model()
    if profile.key == "omni":
        return settings.bl_omni_model()
    if profile.key == "seedance2":
        return settings.seedance2_model()
    if profile.key == "arkcli_video":
        return settings.arkcli_video_model()
    if profile.key == "arkcli_video_fast":
        return settings.arkcli_video_fast_model()
    if profile.key == "seedance25":
        return settings.arkcli_seedance25_model()
    if profile.key == "seedance25_fast":
        return settings.arkcli_seedance25_fast_model()
    if profile.key == "arkcli_image":
        return settings.arkcli_image_model()
    if profile.key == "arkcli_speech":
        return settings.arkcli_tts_model()
    if profile.key in ("arkcli_chat", "arkcli_review"):
        return settings.arkcli_chat_model()
    if profile.key == "mmx_video":
        return settings.mmx_video_model()
    if profile.key == "mmx_image":
        return settings.mmx_image_model()
    if profile.key == "mmx_speech":
        return settings.mmx_tts_model()
    if profile.key == "mmx_text":
        return settings.mmx_text_model()
    if profile.key == "openai":
        return settings.openai_image_model() or profile.default_model
    if profile.key == "openai_text":
        return settings.openai_text_model()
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
        "limits": profile.limits.to_dict(),
    }


def public_descriptor(profile: ModelProfile, *, missing: list[str]) -> dict[str, Any]:
    eff_default = effective_model_id(profile, profile.kinds[0] if profile.kind_models and profile.kinds else "")
    row: dict[str, Any] = {
        "provider": profile.provider,
        "transport": profile.transport,
        "capabilities": list(profile.capabilities),
        "ready": not missing,
        "missing": list(missing),
    }
    if eff_default and eff_default != profile.key or profile.default_model:
        row["default_model"] = eff_default
    if profile.candidates:
        row["candidates"] = list(profile.candidates)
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
    lim_dict = profile.limits.to_dict()
    if lim_dict:
        row["limits"] = lim_dict
    if "video" in profile.capabilities:
        row["unverified"] = list(profile.unverified)
    return row


USD_TO_CNY_REF = 7.25

# Declarative public list-price reference rates (estimate only; actual bills follow provider consoles).
# Text models: USD or CNY per 1M tokens. Image models: USD/CNY per image. Video: per second. TTS: per 1M tokens or 10k chars.
REFERENCE_PRICING: dict[str, dict[str, Any]] = {
    # Bailian (CNY)
    "happywan": {"currency": "CNY", "unit": "video_second", "per_sec": {"480P": 0.40, "720P": 0.60, "1080P": 1.00}, "default_per_sec": 0.60},
    "happywan-prime": {"currency": "CNY", "unit": "video_second", "per_sec": {"480P": 0.60, "720P": 0.90, "1080P": 1.50, "4K": 2.40}, "default_per_sec": 0.90},
    "wan3.0-video": {"currency": "CNY", "unit": "video_second", "per_sec": {"480P": 0.40, "720P": 0.60, "1080P": 1.00}, "default_per_sec": 0.60},
    "qwen-audio-4-tts": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 1.40},
    "qwen-audio-3.1-tts-plus": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 1.40},
    "qwen-audio-3.1-tts-flash": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 1.00},
    "qwen-audio-3.0-tts-plus": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 1.40},
    "qwen-audio-3.0-tts-flash": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 1.00},
    "cosyvoice-v3.5-plus": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 1.50},
    "cosyvoice-v3.5-flash": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 0.80},
    "cosyvoice-v3-flash": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 2.00},
    "qwen3-tts-flash": {"currency": "CNY", "unit": "tts_chars", "per_10k_chars": 0.80},
    "qwen-image-3.5": {
        "currency": "CNY",
        "unit": "image",
        "per_size": {
            "2048*2048": 0.16,
            "2048x2048": 0.16,
            "2688*1536": 0.16,
            "1536*2688": 0.16,
            "2368*1728": 0.16,
            "1728*2368": 0.16,
        },
        "per_image": 0.08,
        "per_ref_image": 0.05,
    },
    "qwen-image-3.0": {"currency": "CNY", "unit": "image", "per_image": 0.18, "per_ref_image": 0.02},
    "qwen4-max": {"currency": "CNY", "unit": "tokens", "input_per_1m": 10.0, "output_per_1m": 30.0},
    # OpenAI (USD)
    "gpt-6.3-astra": {"currency": "USD", "unit": "tokens", "input_per_1m": 8.0, "cached_input_per_1m": 0.4, "output_per_1m": 40.0},
    "gpt-6.2-sol": {"currency": "USD", "unit": "tokens", "input_per_1m": 3.0, "cached_input_per_1m": 0.15, "output_per_1m": 15.0},
    "gpt-image-2.6-sunburst": {"currency": "USD", "unit": "image", "per_size": {"1024x1024": 0.053, "1024x1536": 0.041, "1536x1024": 0.041}, "per_image": 0.048, "per_ref_image": 0.002},
    "gpt-image-2.5-sunburst": {"currency": "USD", "unit": "image", "per_size": {"1024x1024": 0.043, "1024x1536": 0.034, "1536x1024": 0.034}, "per_image": 0.040, "per_ref_image": 0.002},
    # Volcengine Ark (CNY)
    "doubao-seedance-2-6-261215": {"currency": "CNY", "unit": "video_second", "per_sec": {"480P": 0.40, "720P": 0.65, "1080P": 1.10}, "default_per_sec": 0.65},
    "doubao-seedance-2-6-flash-261215": {"currency": "CNY", "unit": "video_second", "per_sec": {"480P": 0.25, "720P": 0.40, "1080P": 0.70}, "default_per_sec": 0.40},
    "doubao-seedream-5-5-261028": {"currency": "CNY", "unit": "image", "per_image": 0.25},
    # MiniMax (CNY)
    "MiniMax-H3": {"currency": "CNY", "unit": "video_second", "per_sec": {"720P": 0.60, "768P": 0.60, "1080P": 1.00}, "default_per_sec": 0.60},
    "MiniMax-H3-Image": {"currency": "CNY", "unit": "image", "per_image": 0.25},
}


def _match_pricing(model_name: str | None) -> dict[str, Any] | None:
    if not model_name:
        return None
    raw = str(model_name).strip()
    if raw in REFERENCE_PRICING:
        return REFERENCE_PRICING[raw]
    low = raw.lower()
    for key, spec in REFERENCE_PRICING.items():
        if low == key.lower() or low.startswith(key.lower() + "-"):
            return spec
    return None


def estimate_call_cost(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """Compute reference cost estimate for one model_calls.jsonl record (pure function, zero I/O)."""
    if record.get("exit_code") not in (None, 0) or record.get("error"):
        return None
    kind = str(record.get("kind") or "")
    if "poll" in kind or "download" in kind:
        return None
    model = record.get("model")
    spec = _match_pricing(str(model) if model else None)
    if not spec:
        return None
    usage = record.get("usage") if isinstance(record.get("usage"), Mapping) else {}
    unit = spec["unit"]
    amount: float | None = None

    if unit == "video_second":
        secs = usage.get("video_seconds")
        if secs is None:
            cmd = record.get("cmd")
            if isinstance(cmd, list) and "--duration" in cmd:
                idx = cmd.index("--duration")
                if idx + 1 < len(cmd):
                    try:
                        secs = float(cmd[idx + 1])
                    except ValueError:
                        secs = None
        if secs is not None and float(secs) > 0:
            res = str(usage.get("resolution") or "720P").upper()
            rate = float((spec.get("per_sec") or {}).get(res, spec.get("default_per_sec", 0.6)))
            amount = float(secs) * rate
    elif unit == "image":
        count = int(usage.get("images") or 1)
        size = str(usage.get("size") or "")
        if not size and isinstance(record.get("cmd"), list) and "--size" in record["cmd"]:
            idx = record["cmd"].index("--size")
            if idx + 1 < len(record["cmd"]):
                size = str(record["cmd"][idx + 1])
        base = float((spec.get("per_size") or {}).get(size, spec.get("per_image", 0.05)))
        ref_n = int(usage.get("ref_images") or 0)
        amount = count * base + ref_n * float(spec.get("per_ref_image", 0.0))
    elif unit == "tokens":
        in_tok = float(usage.get("input_tokens") or 0)
        cached_tok = float(usage.get("cached_tokens") or 0)
        out_tok = float(usage.get("output_tokens") or 0)
        if in_tok > 0 or out_tok > 0:
            billable_in = max(0.0, in_tok - cached_tok)
            amount = (
                (billable_in / 1_000_000.0) * float(spec["input_per_1m"])
                + (cached_tok / 1_000_000.0) * float(spec.get("cached_input_per_1m", spec["input_per_1m"]))
                + (out_tok / 1_000_000.0) * float(spec["output_per_1m"])
            )
    elif unit == "tts_chars":
        chars = usage.get("chars")
        if chars is None and isinstance(record.get("cmd"), list) and "--text" in record["cmd"]:
            idx = record["cmd"].index("--text")
            if idx + 1 < len(record["cmd"]):
                chars = len(str(record["cmd"][idx + 1]))
        if chars is not None and float(chars) > 0:
            amount = (float(chars) / 10_000.0) * float(spec["per_10k_chars"])

    if amount is None:
        return None
    curr = spec["currency"]
    cny = amount if curr == "CNY" else amount * USD_TO_CNY_REF
    usd = amount if curr == "USD" else amount / USD_TO_CNY_REF
    return {"currency": curr, "amount": round(amount, 6), "cny": round(cny, 4), "usd": round(usd, 5)}


def summarize_call_costs(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregate execution durations, units, and reference costs from model_calls.jsonl records."""
    by_model: dict[str, dict[str, Any]] = {}
    by_stage: dict[str, dict[str, Any]] = {}
    total_cny = 0.0
    total_usd = 0.0
    total_duration_ms = 0.0
    priced_calls = 0
    unpriced_calls = 0

    for rec in records:
        if not isinstance(rec, Mapping):
            continue
        kind = str(rec.get("kind") or "unspecified")
        stage = str(rec.get("stage") or "unknown")
        provider = str(rec.get("provider") or "unknown")
        model = str(rec.get("model") or "unknown")
        dur_ms = float(rec.get("duration_ms") or 0.0)
        ok = rec.get("exit_code") in (None, 0) and not rec.get("error")
        total_duration_ms += dur_ms

        s_slot = by_stage.setdefault(stage, {"calls": 0, "ok": 0, "failed": 0, "duration_ms": 0.0, "estimated_cny": 0.0})
        s_slot["calls"] += 1
        s_slot["ok" if ok else "failed"] += 1
        s_slot["duration_ms"] = round(s_slot["duration_ms"] + dur_ms, 2)

        if "poll" in kind or "download" in kind:
            continue

        m_key = f"{provider}:{model}"
        m_slot = by_model.setdefault(
            m_key,
            {
                "provider": provider,
                "model": model,
                "calls": 0,
                "ok": 0,
                "failed": 0,
                "duration_ms": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "reasoning_tokens": 0,
                "images": 0,
                "video_seconds": 0.0,
                "tts_chars": 0,
                "estimated_cny": 0.0,
                "estimated_usd": 0.0,
            },
        )
        m_slot["calls"] += 1
        m_slot["ok" if ok else "failed"] += 1
        m_slot["duration_ms"] = round(m_slot["duration_ms"] + dur_ms, 2)

        usage = rec.get("usage") if isinstance(rec.get("usage"), Mapping) else {}
        if ok:
            m_slot["input_tokens"] += int(usage.get("input_tokens") or 0)
            m_slot["output_tokens"] += int(usage.get("output_tokens") or 0)
            m_slot["reasoning_tokens"] += int(usage.get("reasoning_tokens") or 0)
            m_slot["images"] += int(usage.get("images") or (1 if "image" in kind else 0))
            if usage.get("video_seconds"):
                m_slot["video_seconds"] = round(m_slot["video_seconds"] + float(usage["video_seconds"]), 2)
            if usage.get("chars"):
                m_slot["tts_chars"] += int(usage["chars"])

        est = estimate_call_cost(rec)
        if est is not None:
            priced_calls += 1
            total_cny += est["cny"]
            total_usd += est["usd"]
            m_slot["estimated_cny"] = round(m_slot["estimated_cny"] + est["cny"], 4)
            m_slot["estimated_usd"] = round(m_slot["estimated_usd"] + est["usd"], 5)
            s_slot["estimated_cny"] = round(s_slot["estimated_cny"] + est["cny"], 4)
        elif ok:
            unpriced_calls += 1

    return {
        "estimated": True,
        "usd_to_cny_ref": USD_TO_CNY_REF,
        "note": "Reference list-price estimates based on logged usage; actual billing follows provider console and discounts.",
        "totals": {
            "cny": round(total_cny, 4),
            "usd": round(total_usd, 5),
            "duration_s": round(total_duration_ms / 1000.0, 2),
            "priced_calls": priced_calls,
            "unpriced_calls": unpriced_calls,
        },
        "by_model": by_model,
        "by_stage": by_stage,
    }
