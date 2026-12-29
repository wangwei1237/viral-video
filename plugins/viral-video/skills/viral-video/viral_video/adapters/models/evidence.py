"""Pure offline model evidence, schema validation, and candidate bound evaluation.

Sub-tier 3.3 leaf rules:
- Zero file I/O, zero subprocesses, zero network calls.
- Zero upward imports into `adapters.*` or `adapters.providers.*`.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Iterable, Mapping

from viral_video.adapters.models.catalog import (
    BUILTIN_MODELS,
    ModelProfile,
    effective_model_id,
    estimate_call_cost,
)

SYNC = ("lip_sync", "singing_sync", "beat_sync", "instrument_sync")
TASKS = (
    *SYNC,
    "speaker_binding",
    "accent_consistency",
    "voice_identity_reference",
    "character_identity",
    "product_fidelity",
    "camera_motion",
    "long_take",
    "motion_reference",
)
TASK_STATES = frozenset({"supported", "conditional", "unsupported", "unknown"})
PRICED_EVIDENCE_SCOPES = frozenset({"official_docs", "cli_contract", "candidate_docs"})
_LIMIT_NUM_FIELDS = (
    "images",
    "videos",
    "audios",
    "audio_seconds",
    "video_seconds",
    "image_mb",
    "audio_mb",
    "video_mb",
)


def validate_schema(instance: Any, schema: Mapping[str, Any], path: str = "$") -> None:
    """Validate `instance` against a JSON Schema 2020-12 structural contract using pure stdlib."""
    if "const" in schema and instance != schema["const"]:
        raise ValueError(f"{path}: expected const {schema['const']!r}, got {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        raise ValueError(f"{path}: {instance!r} not in {schema['enum']}")

    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(instance, Mapping):
            raise ValueError(f"{path}: expected object")
        for req in schema.get("required", ()):
            if req not in instance:
                raise ValueError(f"{path}: missing required key {req!r}")
        props = schema.get("properties") or {}
        pat_props = [(re.compile(pat), sub) for pat, sub in (schema.get("patternProperties") or {}).items()]
        addl = schema.get("additionalProperties", True)
        for key, val in instance.items():
            matched = False
            if key in props:
                validate_schema(val, props[key], f"{path}.{key}")
                matched = True
            for regex, sub_schema in pat_props:
                if regex.search(str(key)):
                    validate_schema(val, sub_schema, f"{path}.{key}")
                    matched = True
            if not matched:
                if addl is False:
                    raise ValueError(f"{path}: unexpected property {key!r}")
                if isinstance(addl, Mapping):
                    validate_schema(val, addl, f"{path}.{key}")
    elif expected_type == "array":
        if not isinstance(instance, list):
            raise ValueError(f"{path}: expected array")
        min_items = schema.get("minItems")
        if min_items is not None and len(instance) < int(min_items):
            raise ValueError(f"{path}: expected at least {min_items} item(s)")
        item_schema = schema.get("items")
        if isinstance(item_schema, Mapping):
            for idx, item in enumerate(instance):
                validate_schema(item, item_schema, f"{path}[{idx}]")
    elif expected_type == "string":
        if not isinstance(instance, str):
            raise ValueError(f"{path}: expected string")
        pat = schema.get("pattern")
        if pat and not re.search(pat, instance):
            raise ValueError(f"{path}: string {instance!r} does not match {pat!r}")
        if schema.get("format") == "date":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", instance):
                raise ValueError(f"{path}: invalid ISO date {instance!r}")
            dt.date.fromisoformat(instance)
    elif expected_type == "integer":
        if isinstance(instance, bool) or not isinstance(instance, int):
            raise ValueError(f"{path}: expected integer")
        if "minimum" in schema and instance < schema["minimum"]:
            raise ValueError(f"{path}: {instance} < minimum {schema['minimum']}")
    elif expected_type == "number":
        if isinstance(instance, bool) or not isinstance(instance, (int, float)):
            raise ValueError(f"{path}: expected number")
        if "minimum" in schema and instance < schema["minimum"]:
            raise ValueError(f"{path}: {instance} < minimum {schema['minimum']}")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            raise ValueError(f"{path}: {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
    elif expected_type == "boolean":
        if not isinstance(instance, bool):
            raise ValueError(f"{path}: expected boolean")


def validate_registry(
    data: Mapping[str, Any],
    *,
    profiles: Mapping[str, ModelProfile] = BUILTIN_MODELS,
    schema: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate declarative evidence registry against schema and `catalog.py` single source of truth."""
    if schema is not None:
        validate_schema(data, schema)
    if data.get("version") != 1:
        raise ValueError("Unsupported model evidence schema")
    prof_rules = data.get("profiles")
    refs = data.get("references")
    if not isinstance(prof_rules, Mapping) or not isinstance(refs, Mapping):
        raise ValueError("Invalid model evidence structure")
    if set(prof_rules) != set(profiles):
        diff = sorted(set(prof_rules) ^ set(profiles))
        raise ValueError(f"Evidence profiles out of sync with BUILTIN_MODELS: {diff}")
    for name, rule in prof_rules.items():
        prof = profiles[name]
        for task, status in (rule.get("tasks") or {}).items():
            if task not in TASKS or status not in TASK_STATES:
                raise ValueError(f"Invalid evidence for {name}: {task}")
        for mid in (*rule.get("ids", ()), *prof.candidates):
            if mid and mid != name and mid not in refs:
                raise ValueError(f"Missing reference URL for model candidate {mid!r} on profile {name}")
    return dict(data)


def _native_profile_on_same_transport(
    profile: ModelProfile,
    model_id: str,
    profiles: Mapping[str, ModelProfile] = BUILTIN_MODELS,
) -> ModelProfile:
    """Resolve the native `ModelProfile` when an overridden `model_id` belongs to a sibling tier on the same transport."""
    if not model_id:
        return profile
    low = model_id.lower()
    if any(mid and mid.lower() == low for mid in (profile.default_model, *dict(profile.kind_models).values())):
        return profile
    for other in profiles.values():
        if other.provider != profile.provider or other.transport != profile.transport:
            continue
        if any(mid and mid.lower() == low for mid in (other.default_model, *dict(other.kind_models).values())):
            return other
    return profile


def _baseline_tasks(profile: ModelProfile) -> dict[str, str]:
    if "video" not in profile.capabilities:
        return {}
    states = {k: "unknown" for k in TASKS}
    if "audio_ref" not in profile.features:
        states.update(dict.fromkeys(SYNC, "unsupported"))
    return states


def review(
    profile: ModelProfile,
    data: Mapping[str, Any],
    kind: str = "",
    model: str | None = None,
) -> dict[str, Any]:
    actual = model if model is not None else effective_model_id(profile, kind)
    if profile.provider == "command":
        states = _baseline_tasks(profile)
        states.update({k: "supported" for k in TASKS if k in profile.features})
        return dict(
            profile=profile.key,
            model_id=actual,
            provider=profile.provider,
            transport=profile.transport,
            evidence_scope="declared_external",
            sources=[],
            checked_on=None,
            tasks=states,
            benchmark=None,
            limits=profile.limits.to_dict(),
            notes="外部自定义插件能力由本地配置声明，严格任务须由 Agent 核验实测样片",
        )

    rule = (data.get("profiles") or {}).get(profile.key) or {}
    refs = data.get("references") or {}
    eff_prof = _native_profile_on_same_transport(profile, actual)
    states = _baseline_tasks(eff_prof)

    if actual in (rule.get("ids") or ()):
        states.update(rule.get("tasks") or {})
        return dict(
            profile=profile.key,
            model_id=actual,
            provider=profile.provider,
            transport=profile.transport,
            evidence_scope=rule.get("evidence", "unknown"),
            sources=list(rule.get("sources") or ()),
            checked_on=data.get("checked_on"),
            tasks=states,
            benchmark=None,
            limits=eff_prof.limits.to_dict(),
            notes=rule.get("notes", ""),
        )

    if actual and actual in profile.candidates:
        cand_url = refs.get(actual)
        sources = [cand_url] if cand_url else list(rule.get("sources") or ())
        return dict(
            profile=profile.key,
            model_id=actual,
            provider=profile.provider,
            transport=profile.transport,
            evidence_scope="candidate_docs",
            sources=sources,
            checked_on=data.get("checked_on"),
            tasks=states,
            benchmark=None,
            limits=eff_prof.limits.to_dict(),
            notes=f"已登记候选型号 {actual} 复用 {profile.transport} 通道契约；专项效果不继承主型号结论，请结合样片复核",
        )

    return dict(
        profile=profile.key,
        model_id=actual,
        provider=profile.provider,
        transport=profile.transport,
        evidence_scope="unknown",
        sources=[],
        checked_on=None,
        tasks=states,
        benchmark=None,
        limits={},
        notes="未核实此 ID 与通道的组合，不继承其他版本的效果结论",
    )


def issues(
    profile: ModelProfile,
    data: Mapping[str, Any],
    kind: str | None,
    model: str | None,
    counts: Mapping[str, Any],
    needs: Iterable[str],
    *,
    duration: float | None = None,
    ratio: str | None = None,
    resolution: str | None = None,
) -> set[str]:
    info = review(profile, data, kind or "", model)
    eff_prof = _native_profile_on_same_transport(profile, info["model_id"])
    limits = info["limits"]
    need_set = set(needs)
    bad: set[str] = set()

    if eff_prof is not profile:
        bad.update((need_set - set(TASKS)) - set(eff_prof.features))
        if duration is not None and eff_prof.seconds is not None:
            lo, hi = eff_prof.seconds
            if not lo <= duration <= hi:
                bad.add("duration")
        if ratio and eff_prof.ratios and ratio not in eff_prof.ratios:
            bad.add("ratios")
        if resolution and eff_prof.resolutions and resolution not in eff_prof.resolutions:
            bad.add("resolutions")
        if kind and eff_prof.kinds and kind not in eff_prof.kinds:
            bad.add("kinds")

    if kind == "r2v" and profile.transport == "bl_cli" and "negative_prompt" in need_set:
        bad.add("video_ref_no_negative_prompt")
    if profile.kind_models and kind and model and model != dict(profile.kind_models).get(kind):
        bad.add("model_kind_mismatch")
    if info["evidence_scope"] == "unknown" and (need_set or any(counts.values()) or (kind and kind != "t2v")):
        bad.add("unverified_model_override")
    for key in need_set.intersection(TASKS):
        if info["tasks"].get(key) != "supported":
            bad.add(f"{key}:{info['tasks'].get(key, 'unknown')}")
    for name in _LIMIT_NUM_FIELDS:
        if name in limits and counts.get(name, 0) > limits[name]:
            bad.add(f"{name}>{limits[name]}")
    visuals = counts.get("images", 0) + counts.get("videos", 0)
    audio = counts.get("audios", 0)
    if audio and not visuals and limits.get("requires_visual"):
        bad.add("audio_requires_visual")
    if limits.get("pair_voice") and audio > visuals:
        bad.add("audio_exceeds_visual_slots")
    if limits.get("exclusive_last_frame") and kind == "r2v" and "last_frame" in need_set:
        bad.add("last_frame_conflicts_with_multimodal_refs")
    if info["model_id"] == "MiniMax-Hailuo-2.3-Fast" and kind != "i2v":
        bad.add("fast_requires_i2v")
    return bad


def reference_cost(
    info: Mapping[str, Any],
    duration: float | None,
    resolution: str | None,
) -> dict[str, Any] | None:
    if info.get("evidence_scope") not in PRICED_EVIDENCE_SCOPES or duration is None:
        return None
    model_id = info.get("model_id")
    return estimate_call_cost(dict(model=model_id, usage=dict(video_seconds=duration, resolution=resolution)))
