"""Pure declarative model profiles, top-2 version candidates, and provider-qualified alias resolution.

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
    "bailian:qwen_audio_tts": "bailian_tts",
    "bailian:cosyvoice": "cosyvoice",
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
    "speech": "cosyvoice",
    "text": "agent",
    "creative": "agent",
    "script": "agent",
    "storyboard": "agent",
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
    candidates: tuple[str, ...] = ()
    kind_models: tuple[tuple[str, str], ...] = ()
    command: tuple[str, ...] = ()
    async_collect: bool = False
    timeout: int | None = None
    unverified: tuple[str, ...] = ()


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
        default_model="qwen-image-3.0",
        candidates=("qwen-image-3.0", "qwen-image-2.1-pro"),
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
    ),
    # --- Speech / TTS ---
    "cosyvoice": ModelProfile(
        key="cosyvoice",
        provider="bailian",
        transport="bl_cli",
        capabilities=("speech",),
        tools=("bl",),
        default_model="cosyvoice-v3.5-flash",
        candidates=("cosyvoice-v3.5-flash", "cosyvoice-v3-flash"),
    ),
    "bailian_tts": ModelProfile(
        key="bailian_tts",
        provider="bailian",
        transport="bl_cli",
        capabilities=("speech",),
        tools=("bl",),
        default_model="qwen-audio-3.1-tts-flash",
        candidates=("qwen-audio-3.1-tts-flash", "qwen-audio-3.0-tts-flash"),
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
        default_model="qwen-audio-3.1-asr",
        candidates=("qwen-audio-3.1-asr", "fun-asr"),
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
        if not isinstance(cmd, list) or not cmd or not Path(cmd[0]).is_absolute():
            raise ValueError("Use absolute executable argv for " + str(name))
        seconds_raw = item.get("seconds")
        seconds = (int(seconds_raw[0]), int(seconds_raw[1])) if isinstance(seconds_raw, (list, tuple)) and len(seconds_raw) == 2 else None
        unverified: tuple[str, ...] = ()
        if "video" in caps:
            unverified = tuple(k for k in ("ratios", "resolutions", "kinds", "seconds") if k not in item)
        raw_cands = item.get("candidates") or ()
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
        if tts_env.startswith("qwen"):
            return "qwen_tts"
    return DEFAULTS.get(stage, "auto")


def narration_options(profile_key: str) -> dict[str, Any]:
    default_models = {
        "qwen_tts": "qwen3-tts-flash",
        "bailian_tts": settings.bl_tts_model(),
        "cosyvoice": settings.bl_cosyvoice_model(),
        "arkcli_speech": settings.arkcli_tts_model(),
        "mmx_speech": settings.mmx_tts_model(),
    }
    default_voices = {
        "cosyvoice": "longanyang",
        "bailian_tts": "longanlingxin_v3.1",
        "arkcli_speech": "zh_female_vv_uranus_bigtts",
        "mmx_speech": "English_expressive_narrator",
    }
    return dict(
        voice=os.getenv("VIRAL_NARRATOR_VOICE", default_voices.get(profile_key, "default")),
        rate=settings.narrator_speech_rate(),
        model=os.getenv("VIRAL_NARRATOR_TTS_MODEL", default_models.get(profile_key, "")),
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
    if "video" in profile.capabilities:
        row["unverified"] = list(profile.unverified)
    return row
