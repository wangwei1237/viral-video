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
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from viral_video.adapters import multimodal, review as review_adapter, video as video_adapter
from viral_video.adapters.models import evidence
from viral_video.adapters.models.catalog import (
    BUILTIN_MODELS,
    CREATIVE_STAGES,
    PROVIDER_ALIASES,
    ROUTED_STAGES,
    ModelProfile,
    all_profiles,
    capability_for_stage,
    effective_model_id,
    fingerprint_dict,
    global_stage_default,
    narration_options,
    normalize_identifier,
    parse_external_profiles,
    profile_supports_stage,
    public_descriptor,
    split_model_target,
    stage_default,
    summarize_call_costs,
)
from viral_video.adapters.providers.registry import command_provider, discover_vendor_models, probe_missing
from viral_video.core import settings

_AGENT_STAGES = frozenset({"review", "continuity", "text", "search", *CREATIVE_STAGES})


def _load_config() -> dict[str, Any]:
    inline_json = os.environ.get("VIRAL_PROVIDERS_JSON", "").strip()
    if inline_json:
        try:
            parsed = json.loads(inline_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid VIRAL_PROVIDERS_JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("VIRAL_PROVIDERS_JSON must decode to a JSON object")
        return parsed
    p = settings.providers_file()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except PermissionError as exc:
        raise PermissionError(
            f"Cannot read global providers config '{p}': {exc}. "
            "Grant read access to the config directory in your terminal sandbox, "
            "retry outside the sandbox, set VIRAL_PROVIDERS_JSON / VIRAL_CONFIG_DIR, "
            "or mirror config once via `viral <PROJECT> config sync-sandbox <dir>`."
        ) from exc


@lru_cache(maxsize=1)
def evidence_registry() -> dict[str, Any]:
    """Load and validate offline model evidence once at the Sub-tier 3.1 router boundary."""
    raw_data = json.loads((settings.SKILL_ROOT / "config/models/evidence.json").read_text(encoding="utf-8"))
    raw_schema = json.loads((settings.SKILL_ROOT / "config/models/capability_schema.json").read_text(encoding="utf-8"))
    return evidence.validate_registry(raw_data, profiles=BUILTIN_MODELS, schema=raw_schema)


def summarize_costs(records: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize execution durations, usage units, and reference costs from telemetry records."""
    return summarize_call_costs(records)


def _profiles_and_config() -> tuple[dict[str, ModelProfile], dict[str, Any]]:
    cfg = _load_config()
    return all_profiles(cfg), cfg


def _agent_profile(stage: str) -> ModelProfile:
    return ModelProfile(key="agent", provider="agent", transport="agent", capabilities=(stage,))


def catalog() -> dict[str, dict[str, Any]]:
    profiles, _ = _profiles_and_config()
    return {name: public_descriptor(prof, missing=probe_missing(prof)) for name, prof in profiles.items()}


def _load_env_json(var_name: str, default: Any) -> Any:
    raw = os.environ.get(var_name)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _select_stage_target(
    stage: str,
    requested: str | None = None,
    *,
    cfg: Mapping[str, Any] | None = None,
    extra_project_fallback: str | None = None,
) -> tuple[str, str, str | None]:
    """Select the effective raw model target and provenance source for `stage`.

    Strict priority:
      1. Explicit CLI/call `requested` (`source="cli"`)
      2. Env vars & verified `user_overrides` (`source="env"` or `"user_prompt"`)
      3. User global `providers.json` `defaults` (`source="global_config"`, when non-`"auto"`)
      4. Project fallbacks from `production_plan.json` / `creative_plan.json` (`source="project_fallback"`)
      5. Built-in defaults (`source="builtin_default"` or `"global_config"` if global set `"auto"`)
    """
    if requested and requested.strip():
        return requested.strip(), "cli", None

    if cfg is None:
        cfg = _load_config()

    user_overrides = _load_env_json("VIRAL_USER_OVERRIDES", {})
    if isinstance(user_overrides, dict):
        uo_entry = user_overrides.get(stage)
        if not uo_entry and stage in CREATIVE_STAGES:
            uo_entry = user_overrides.get("text")
        if isinstance(uo_entry, dict) and str(uo_entry.get("target") or "").strip():
            return str(uo_entry["target"]).strip(), str(uo_entry.get("source") or "user_prompt"), None

    proj_map = _load_env_json("VIRAL_PROJECT_FALLBACKS", None)
    if not isinstance(proj_map, dict):
        proj_map = _load_env_json("VIRAL_SERVICES", {})
    proj_val: str | None = None
    if isinstance(proj_map, dict):
        raw_p = proj_map.get(stage)
        if not raw_p and stage in CREATIVE_STAGES:
            raw_p = proj_map.get("text")
        if isinstance(raw_p, str) and raw_p.strip():
            proj_val = raw_p.strip()
    if extra_project_fallback and extra_project_fallback.strip() and not proj_val:
        proj_val = extra_project_fallback.strip()

    global_val = global_stage_default(stage, cfg)
    if global_val is not None and global_val.lower() != "auto":
        ignored = None
        if proj_val and proj_val.lower() != "auto":
            profiles = all_profiles(cfg)
            ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
            g_pair = split_model_target(global_val, ext_keys, stage=stage)
            p_pair = split_model_target(proj_val, ext_keys, stage=stage)
            if p_pair != g_pair:
                ignored = proj_val
        return global_val, "global_config", ignored

    if proj_val:
        return proj_val, "project_fallback", None

    builtin_val = stage_default(stage, cfg)
    source = "global_config" if (global_val is not None and global_val.lower() == "auto") else "builtin_default"
    return builtin_val, source, None


def resolve_video_target(*, shot_choice: str | None = None, project_video: str | None = None) -> str:
    """Resolve the video model target for a shot honoring strict user > global > project > auto priority."""
    if shot_choice and shot_choice.strip() and shot_choice.strip().lower() != "auto":
        return shot_choice.strip()
    raw_target, _, _ = _select_stage_target("video", extra_project_fallback=project_video)
    return raw_target or "auto"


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
    summary = routing_summary()
    out: dict[str, Any] = {
        "global_config_path": summary["config_path"],
        "global_defaults": summary["global_defaults"],
        "effective_routes": (
            {modality: summary["effective_routes"][modality]}
            if modality and modality in summary["effective_routes"]
            else summary["effective_routes"]
        ),
        "configured": configured,
    }
    if summary["routing_warnings"]:
        out["routing_warnings"] = summary["routing_warnings"]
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
    counts=None,
    explain=None,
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

    if explain is not None:
        candidates = [k for k, p in profiles.items() if profile_supports_stage(p, stage)]
    ev_data = evidence_registry() if (stage == "video" or explain is not None) else {}
    reasons: dict[str, list[str]] = {}
    for raw_key in candidates:
        key, cand_model = split_model_target(str(raw_key), ext_keys, stage=stage)
        prof = profiles.get(key)
        if prof is None or not profile_supports_stage(prof, stage):
            continue
        override = (explicit_model if key == target else None) or cand_model
        bad = set(features) - set(prof.features)
        if stage == "video" and (kind or set(features).intersection(evidence.TASKS)):
            bad.difference_update(evidence.TASKS)
            bad.update(
                evidence.issues(
                    prof,
                    ev_data,
                    kind,
                    override,
                    counts or {},
                    features,
                    duration=duration,
                    ratio=ratio,
                    resolution=resolution,
                )
            )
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
        if explain is not None:
            info = evidence.review(prof, ev_data, kind or "", override)
            info.update(
                missing=sorted(bad),
                runtime_missing=probe_missing(prof),
                reference_cost=evidence.reference_cost(info, duration, resolution),
            )
            explain.append(info)
            continue
        if not bad:
            return key, override
        reasons[key] = sorted(bad)
    if explain is not None:
        return "", None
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


def describe_models(names):
    profiles, _ = _profiles_and_config()
    ev_data = evidence_registry()
    external = frozenset(k for k, p in profiles.items() if p.provider == "command")
    result = []
    for name in names:
        key, model = split_model_target(name, external, stage="video")
        if key not in profiles:
            key, model = split_model_target(name, external)
        if key not in profiles:
            raise ValueError(f"Unknown model: {name}")
        prof = profiles[key]
        kind = next((k for k, m in prof.kind_models if m == model), "r2v" if prof.kind_models else "")
        info = evidence.review(prof, ev_data, kind, model)
        info.update(
            interface=public_descriptor(prof, missing=probe_missing(prof)),
            kind_models=dict(prof.kind_models),
            candidate_sources={c: ev_data["references"].get(c) for c in prof.candidates},
        )
        result.append(info)
    return result


def video_decision(requested, *, counts, audit=False, **options):
    rows = [] if audit else None
    key, override = resolve_with_model("video", requested, counts=counts, explain=rows, check=not audit, **options)
    if audit:
        return dict(
            requested=requested,
            requirements=sorted(options["features"]),
            counts=counts,
            compatible=[r["profile"] for r in rows if not r["missing"] and not r["runtime_missing"]],
            candidates=rows,
            decision_required=True,
        )
    prof = _profiles_and_config()[0][key]
    info = evidence.review(prof, evidence_registry(), options["kind"], override)
    return dict(
        **info,
        requested=requested,
        counts=counts,
        reference_cost=evidence.reference_cost(info, options["duration"], options["resolution"]),
    )


def service_spec(stage: str, *, check: bool = True) -> tuple[str, str | None]:
    raw_target, _, _ = _select_stage_target(stage)
    return resolve_with_model(stage, raw_target, check=check)


def service(stage: str) -> str:
    return service_spec(stage)[0]


def describe_stage_route(stage: str, requested: str | None = None) -> dict[str, Any]:
    """Describe the resolved routing target (host agent or external model profile) and provenance for a stage."""
    raw_target, source, ignored_project = _select_stage_target(stage, requested)
    try:
        if raw_target.lower() == "auto":
            try:
                key, explicit_model = resolve_with_model(stage, raw_target, check=True)
            except ValueError:
                key, explicit_model = resolve_with_model(stage, raw_target, check=False)
        else:
            key, explicit_model = resolve_with_model(stage, raw_target, check=False)
    except ValueError as exc:
        out_err: dict[str, Any] = {
            "delegate": "unresolved",
            "provider": None,
            "profile": raw_target,
            "model": None,
            "source": source,
            "ready": False,
            "missing": [],
            "error": str(exc),
        }
        if ignored_project:
            out_err["ignored_project_override"] = ignored_project
        return out_err

    if key == "agent":
        out_agent: dict[str, Any] = {
            "delegate": "agent",
            "provider": "agent",
            "profile": "agent",
            "model": None,
            "source": source,
            "ready": True,
            "missing": [],
        }
        if ignored_project:
            out_agent["ignored_project_override"] = ignored_project
        return out_agent

    profiles, _ = _profiles_and_config()
    prof = profiles[key]
    missing = probe_missing(prof)
    eff_model = explicit_model or effective_model_id(prof)
    out: dict[str, Any] = {
        "delegate": "external",
        "provider": prof.provider,
        "profile": key,
        "model": eff_model,
        "candidates": list(prof.candidates) if prof.candidates else ([eff_model] if eff_model else []),
        "source": source,
        "ready": not missing,
        "missing": missing,
    }
    if ignored_project:
        out["ignored_project_override"] = ignored_project
    return out


def effective_routes(stages: Iterable[str] = ROUTED_STAGES) -> dict[str, dict[str, Any]]:
    return {stage: describe_stage_route(stage) for stage in stages}


def routing_summary() -> dict[str, Any]:
    cfg_path = settings.providers_file()
    cfg = _load_config()
    routes = effective_routes()
    rejected = _load_env_json("VIRAL_REJECTED_OVERRIDES", [])
    warnings: list[str] = [str(w) for w in rejected] if isinstance(rejected, list) else []
    for stage, info in routes.items():
        ignored = info.get("ignored_project_override")
        if ignored:
            warnings.append(
                f"Stage '{stage}': ignored project override '{ignored}' because global providers.json pins "
                f"'{info.get('provider')}:{info.get('model') or info.get('profile')}'. "
                "Use user_overrides (with an exact quote from initialPrompt.md), VIRAL_*_MODEL env, or --provider to override."
            )
    return {
        "config_path": str(cfg_path),
        "global_defaults": dict(cfg.get("defaults") or {}) if isinstance(cfg.get("defaults"), Mapping) else {},
        "effective_routes": routes,
        "routing_warnings": warnings,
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


def prepare_review(name: str, *, explicit_model: str | None = None) -> dict[str, Any]:
    """Validate and freeze external review model identity and adapter revision."""
    if name == "agent":
        raise ValueError("--with-review requires a configured external review service (current review route is 'agent')")
    profiles, _ = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    key = normalize_identifier(name, ext_keys)
    prof = profiles[key]
    if prof.key in ("omni", "arkcli_review") and not review_adapter.review_enabled():
        raise ValueError("--with-review cannot run while VIRAL_REVIEW_MODEL is empty")
    override = review_adapter._omni_model_override() if prof.key in ("omni", "arkcli_review") else None
    model_id = override or explicit_model or effective_model_id(prof)
    revision = hashlib.sha256(json.dumps(fingerprint_dict(prof), sort_keys=True).encode("utf-8")).hexdigest()
    return dict(
        review_model_id=model_id,
        review_adapter_revision=revision,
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
    *,
    sync_audio: str | None = None,
) -> str | None:
    profiles, _ = _profiles_and_config()
    ext_keys = frozenset(k for k, p in profiles.items() if p.provider == "command")
    prof = profiles[normalize_identifier(name, ext_keys)]
    return video_adapter.prepare_voices(prof, ep, sid, entries, audios, media, sync_audio=sync_audio)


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
        raise ValueError(f"Unknown external advisor/provider: {name}")
    return command_provider().invoke_raw(ext[name], stage, payload)


def review_clip(*, review_key: str | None = None, **kwargs: Any) -> dict[str, Any]:
    key = review_key or service("review")
    if key == "agent":
        return dict(verdict="PENDING", score=None)
    profiles, _ = _profiles_and_config()
    return review_adapter.execute_review(profiles[key], **kwargs)


def validate_review(data: Mapping[str, Any]) -> dict[str, Any]:
    return review_adapter.validate_review(data)
