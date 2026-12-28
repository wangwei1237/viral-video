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
    CREATIVE_STAGES,
    PROVIDER_ALIASES,
    ModelProfile,
    all_profiles,
    capability_for_stage,
    effective_model_id,
    fingerprint_dict,
    narration_options,
    normalize_identifier,
    parse_external_profiles,
    profile_supports_stage,
    public_descriptor,
    split_model_target,
    stage_default,
)
from viral_video.adapters.providers.registry import command_provider, discover_vendor_models, probe_missing
from viral_video.core import settings

_AGENT_STAGES = frozenset({"review", "continuity", "text", "search", *CREATIVE_STAGES})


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
        norm_prov = PROVIDER_ALIASES.get(provider.strip().lower(), provider.strip())
    profiles, _ = _profiles_and_config()
    configured: dict[str, list[dict[str, Any]]] = {}
    for name, prof in profiles.items():
        if norm_prov and prof.provider != norm_prov:
            continue
        if modality and not profile_supports_stage(prof, modality):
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


def resolve_with_model(
    stage: str,
    requested: str | None = None,
    *,
    features=(),
    duration: float | None = None,
    ratio: str | None = None,
    resolution: str | None = None,
    kind: str | None = None,
    check: bool = True,
) -> tuple[str, str | None]:
    profiles, cfg = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    raw_target = requested or stage_default(stage, cfg)
    target, explicit_model = split_model_target(raw_target, ext_keys, stage=stage)
    if target == "agent" and stage in _AGENT_STAGES:
        return "agent", None

    priority_cfg = cfg.get("priority") or {}
    if target == "auto":
        candidates = priority_cfg.get(stage) or priority_cfg.get(capability_for_stage(stage)) or list(profiles)
    else:
        candidates = [target]

    reasons: dict[str, list[str]] = {}
    for raw_key in candidates:
        key, cand_model = split_model_target(str(raw_key), ext_keys, stage=stage)
        prof = profiles.get(key)
        if prof is None or not profile_supports_stage(prof, stage):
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
            return key, explicit_model or cand_model
        reasons[key] = sorted(bad)
    raise ValueError(f"No compatible {stage} adapter for {target}: {reasons}")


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
    key, _ = resolve_with_model(
        stage,
        requested,
        features=features,
        duration=duration,
        ratio=ratio,
        resolution=resolution,
        kind=kind,
        check=check,
    )
    return key


def service_spec(stage: str, *, check: bool = True) -> tuple[str, str | None]:
    overrides = json.loads(os.environ.get("VIRAL_SERVICES", "{}"))
    requested = overrides.get(stage)
    if not requested and stage in CREATIVE_STAGES:
        requested = overrides.get("text")
    return resolve_with_model(stage, requested, check=check)


def service(stage: str) -> str:
    return service_spec(stage)[0]


def describe_stage_route(stage: str, requested: str | None = None) -> dict[str, Any]:
    """Describe the resolved routing target (host agent or external model profile) for a stage."""
    key, explicit_model = resolve_with_model(stage, requested, check=False) if requested else service_spec(stage, check=False)
    if key == "agent":
        return {
            "delegate": "agent",
            "provider": "agent",
            "profile": "agent",
            "model": None,
            "ready": True,
            "missing": [],
        }
    profiles, _ = _profiles_and_config()
    prof = profiles[key]
    missing = probe_missing(prof)
    eff_model = explicit_model or effective_model_id(prof)
    return {
        "delegate": "external",
        "provider": prof.provider,
        "profile": key,
        "model": eff_model,
        "candidates": list(prof.candidates) if prof.candidates else ([eff_model] if eff_model else []),
        "ready": not missing,
        "missing": missing,
    }


def _resolve_profile_and_model(
    stage: str,
    name: str | None = None,
    *,
    model_hint: str | None = None,
    check: bool = True,
) -> tuple[ModelProfile, str | None]:
    if name:
        key, explicit_model = resolve_with_model(stage, name, check=check)
    elif model_hint:
        profiles, _ = _profiles_and_config()
        ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
        cand_key, cand_model = split_model_target(model_hint, ext_keys, stage=stage)
        prof_match = profiles.get(cand_key)
        if prof_match is not None and profile_supports_stage(prof_match, stage):
            key, explicit_model = resolve_with_model(stage, model_hint, check=check)
            explicit_model = explicit_model or cand_model or model_hint
        else:
            key, explicit_model = service_spec(stage, check=check)
    else:
        key, explicit_model = service_spec(stage, check=check)
    if key == "agent":
        return _agent_profile(stage), None
    profiles, _ = _profiles_and_config()
    return profiles[key], explicit_model


def _resolve_profile(stage: str, name: str | None = None, *, check: bool = True) -> ModelProfile:
    return _resolve_profile_and_model(stage, name, check=check)[0]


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
    req_provider = str(name or payload.get("provider") or "").strip() or None
    req_model = str(payload.get("model") or "").strip() or None
    prof, explicit_model = _resolve_profile_and_model(stage, req_provider, model_hint=req_model)
    effective_payload = dict(payload)
    if explicit_model and not effective_payload.get("model"):
        effective_payload["model"] = explicit_model
    return multimodal.execute(prof, stage, effective_payload)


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
