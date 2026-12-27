"""Capability router and modality adapter trunk (Sub-tier 3.1 root).

Decouples upper application orchestration from underlying Providers and Models:
  Application -> Adapter Router -> Modality Adapter (video / multimodal / review)
                                -> Provider Transport (bailian / volc_ark / openai / command / agent)
                                -> Declarative Model Profile (models/catalog.py)
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters import multimodal, review as review_adapter, video as video_adapter
from viral_video.adapters.models.catalog import (
    ModelProfile,
    all_profiles,
    effective_model_id,
    fingerprint_dict,
    narration_options,
    normalize_identifier,
    parse_external_profiles,
    public_descriptor,
    stage_default,
)
from viral_video.adapters.providers.registry import command_provider, discover_vendor_models, probe_missing
from viral_video.core import settings

_AGENT_STAGES = frozenset({"review", "continuity", "text", "search"})


def _load_config() -> dict[str, Any]:
    p = settings.providers_file()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _profiles_and_config() -> tuple[dict[str, ModelProfile], dict[str, Any]]:
    cfg = _load_config()
    return all_profiles(cfg), cfg


def _agent_profile(stage: str) -> ModelProfile:
    return ModelProfile(key="agent", provider="agent", transport="agent", capabilities=(stage,))


def catalog() -> dict[str, dict[str, Any]]:
    profiles, _ = _profiles_and_config()
    return {name: public_descriptor(prof, missing=probe_missing(prof)) for name, prof in profiles.items()}


def discover_models(
    *,
    provider: str | None = None,
    modality: str | None = None,
    live: bool = False,
    limit: int = 6,
) -> dict[str, Any]:
    norm_prov = None
    if provider:
        from viral_video.adapters.models.catalog import PROVIDER_ALIASES

        norm_prov = PROVIDER_ALIASES.get(provider.strip(), provider.strip())
    profiles, _ = _profiles_and_config()
    configured: dict[str, list[dict[str, Any]]] = {}
    for name, prof in profiles.items():
        if norm_prov and prof.provider != norm_prov:
            continue
        if modality and modality not in prof.capabilities:
            continue
        miss = probe_missing(prof)
        eff = effective_model_id(prof, prof.kinds[0] if prof.kind_models and prof.kinds else "")
        configured.setdefault(prof.provider, []).append(
            {
                "profile": name,
                "transport": prof.transport,
                "capabilities": list(prof.capabilities),
                "ready": not miss,
                "default_model": eff,
                "candidates": list(prof.candidates) if prof.candidates else ([eff] if eff else []),
            }
        )
    out: dict[str, Any] = {"configured": configured}
    if live:
        out["live_cli_catalog"] = discover_vendor_models(provider=norm_prov, modality=modality, limit=limit)
    return out


def resolve(
    stage: str,
    requested: str | None = None,
    *,
    features=(),
    duration: float | None = None,
    ratio: str | None = None,
    resolution: str | None = None,
    kind: str | None = None,
    check: bool = True,
) -> str:
    profiles, cfg = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    raw_target = requested or stage_default(stage, cfg)
    target = normalize_identifier(raw_target, ext_keys)
    if target == "agent" and stage in _AGENT_STAGES:
        return "agent"

    candidates = (cfg.get("priority") or {}).get(stage, list(profiles)) if target == "auto" else [target]
    reasons: dict[str, list[str]] = {}
    for raw_key in candidates:
        key = normalize_identifier(str(raw_key), ext_keys)
        prof = profiles.get(key)
        if prof is None or stage not in prof.capabilities:
            continue
        bad = set(features) - set(prof.features)
        if duration is not None and prof.seconds is not None:
            lo, hi = prof.seconds
            if not lo <= duration <= hi:
                bad.add("duration")
        if ratio and prof.ratios and ratio not in prof.ratios:
            bad.add("ratios")
        if resolution and prof.resolutions and resolution not in prof.resolutions:
            bad.add("resolutions")
        if kind and prof.kinds and kind not in prof.kinds:
            bad.add("kinds")
        if check:
            bad.update(probe_missing(prof))
        if not bad:
            return key
        reasons[key] = sorted(bad)
    raise ValueError(f"No compatible {stage} adapter for {target}: {reasons}")


def service(stage: str) -> str:
    overrides = json.loads(os.environ.get("VIRAL_SERVICES", "{}"))
    return resolve(stage, overrides.get(stage))


def _resolve_profile(stage: str, name: str | None = None, *, check: bool = True) -> ModelProfile:
    key = resolve(stage, name, check=check) if name else service(stage)
    if key == "agent":
        return _agent_profile(stage)
    profiles, _ = _profiles_and_config()
    return profiles[key]


def prepare(name: str, kind: str) -> dict[str, Any]:
    """Freeze effective provider, model_id, and adapter revision hash without storing credentials."""
    profiles, _ = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    key = normalize_identifier(name, ext_keys)
    prof = profiles[key]
    revision = hashlib.sha256(json.dumps(fingerprint_dict(prof), sort_keys=True).encode("utf-8")).hexdigest()
    return dict(
        model_id=effective_model_id(prof, kind),
        adapter_revision=revision,
        voice_mode=prof.voice_mode,
    )


def worker_timeout(name: str) -> int:
    profiles, _ = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    prof = profiles.get(normalize_identifier(name, ext_keys))
    child = (prof.timeout if (prof and prof.timeout is not None) else None) or settings.render_timeout_s()
    return int(child) + settings.review_timeout_s() + 600


def narration_defaults(name: str) -> dict[str, Any]:
    return narration_options(name)


def prepare_voices(
    name: str,
    ep: Path,
    sid: str,
    entries: list[tuple[str, str]],
    audios: list[str],
    media: list[str],
) -> str | None:
    profiles, _ = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    prof = profiles[normalize_identifier(name, ext_keys)]
    return video_adapter.prepare_voices(prof, ep, sid, entries, audios, media)


def render_video(name: str, **kwargs: Any) -> dict[str, Any]:
    prof = _resolve_profile("video", name)
    return video_adapter.render_clip(prof, **kwargs)


def collect_remote(provider_name: str, remote_id: str, dest: Path, details: dict[str, Any]) -> None:
    prof = _resolve_profile("video", provider_name)
    video_adapter.collect_clip(prof, remote_id, dest, details)


def execute_service(stage: str, payload: Mapping[str, Any], name: str | None = None) -> dict[str, Any]:
    if stage == "review":
        key = resolve("review", name) if name else service("review")
        if key == "agent":
            return {"delegate": "agent", "request": dict(payload)}
        profiles, _ = _profiles_and_config()
        return review_adapter.execute_review(profiles[key], **payload)
    # Validate request schema upfront even when delegated to agent
    from viral_video.ports.contracts import ServiceRequest

    ServiceRequest(stage, payload).validate()
    prof = _resolve_profile(stage, name)
    return multimodal.execute(prof, stage, payload)


def invoke_external(name: str, stage: str, payload: Any) -> dict[str, Any]:
    ext = parse_external_profiles(_load_config())
    if name not in ext:
        raise KeyError(name)
    return command_provider().invoke_raw(ext[name], stage, payload)


def review_clip(**kwargs: Any) -> dict[str, Any]:
    key = service("review")
    if key == "agent":
        return dict(verdict="PENDING", score=None)
    profiles, _ = _profiles_and_config()
    return review_adapter.execute_review(profiles[key], **kwargs)


def validate_review(data: Mapping[str, Any]) -> dict[str, Any]:
    return review_adapter.validate_review(data)
