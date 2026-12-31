"""6-axis video clip review modality adapter (rubric assembly, portrait binding, and veto scoring).

Sub-tier 3.1 branch rules:
- Zero imports from sibling modality adapters (`video`, `multimodal`).
- Zero direct subprocess execution; VLM transport is delegated to `providers`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile
from viral_video.adapters.providers.registry import get_provider
from viral_video.core import settings
from viral_video.ports.contracts import ServiceRequest

_RUBRIC = settings.SKILL_ROOT / "references" / "craft" / "review_rubric.md"
AXES = ("logic", "proportion", "physics", "style", "cast_match", "dialog_attribution")
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def _env(name: str, default: str = "") -> str:
    v = os.environ.get(name)
    return default if v is None else v


def review_enabled() -> bool:
    raw = _env("VIRAL_REVIEW_MODEL", default="__unset__")
    return True if raw == "__unset__" else bool(raw.strip())


def threshold() -> float:
    try:
        return float(_env("VIRAL_REVIEW_THRESHOLD", default="7.0"))
    except (TypeError, ValueError):
        return 7.0


def _veto_floor() -> float:
    try:
        return float(_env("VIRAL_REVIEW_VETO_FLOOR", default="5.0"))
    except (TypeError, ValueError):
        return 5.0


def _omni_model_override() -> str | None:
    v = _env("VIRAL_REVIEW_OMNI_MODEL", default="").strip()
    return v or None


def validate_review(data: Mapping[str, Any]) -> dict[str, Any]:
    score = float(data["score"])
    if not 0 <= score <= 10 or not str(data.get("critique", "")).strip():
        raise ValueError("Review requires evidence and score 0–10")
    return dict(
        data,
        score=score,
        verdict="ACCEPT" if score >= 7 and data.get("verdict", "ACCEPT") == "ACCEPT" else "REJECT",
    )


def _scan_for_portrait(ep_dir: Path, character: str) -> Path | None:
    for folder in (ep_dir / "cast" / character, ep_dir.parent / "cast" / character):
        if not folder.is_dir():
            continue
        imgs = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS)
        if imgs:
            return imgs[0]
    return None


def _resolve_cast_portraits(ep_dir: Path, characters: list[str]) -> tuple[list[Path], list[str]]:
    if not characters:
        return [], []
    cast_path = ep_dir / "cast.json"
    by_name: dict[str, str] = {}
    if cast_path.exists():
        try:
            data = json.loads(cast_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                records = data.get("characters") if isinstance(data.get("characters"), list) else list(data.values())
                for c in records:
                    if not isinstance(c, dict):
                        continue
                    name = c.get("name")
                    img = c.get("image_local") or ((c.get("images") or [None])[0])
                    if name and img:
                        by_name[name] = img
        except (json.JSONDecodeError, OSError):
            pass

    resolved: list[Path] = []
    missing: list[str] = []
    for ch in characters:
        p = by_name.get(ch)
        path = Path(p) if p else None
        if path and path.exists():
            resolved.append(path)
            continue
        scanned = _scan_for_portrait(ep_dir, ch)
        if scanned:
            resolved.append(scanned)
        else:
            missing.append(ch)
    return resolved, missing


def _coerce_scores(obj: object) -> dict[str, Any] | None:
    if not isinstance(obj, dict) or not all(k in obj for k in AXES):
        return None
    breakdown: dict[str, float] = {}
    for k in AXES:
        try:
            breakdown[k] = float(obj[k])
        except (TypeError, ValueError):
            return None
    verdict = str(obj.get("verdict", "")).upper().strip()
    critique = obj.get("critique", "")
    violations = obj.get("physics_violations", [])
    if not isinstance(violations, list) or not all(isinstance(fid, str) for fid in violations):
        return None
    return {
        "physics_violations": violations,
        "breakdown": breakdown,
        "verdict": verdict if verdict in ("ACCEPT", "REJECT") else "",
        "critique": critique if isinstance(critique, str) else "",
    }


def _iter_json_objects(text: str):
    depth = 0
    start = -1
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start >= 0:
                    yield text[start : i + 1]


def _search_scores(node: object, _depth: int = 0) -> dict[str, Any] | None:
    if _depth > 6:
        return None
    direct = _coerce_scores(node)
    if direct:
        return direct
    if isinstance(node, dict):
        for v in node.values():
            found = _search_scores(v, _depth + 1)
            if found:
                return found
    elif isinstance(node, list):
        for v in node:
            found = _search_scores(v, _depth + 1)
            if found:
                return found
    elif isinstance(node, str):
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", node.strip()).strip()
        if "{" in s:
            try:
                return _search_scores(json.loads(s), _depth + 1)
            except (json.JSONDecodeError, ValueError):
                for cand in _iter_json_objects(s):
                    try:
                        got = _coerce_scores(json.loads(cand))
                    except (json.JSONDecodeError, ValueError):
                        got = None
                    if got:
                        return got
    return None


def parse_omni_output(stdout: str) -> dict[str, Any] | None:
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        return _search_scores(json.loads(text))
    except (json.JSONDecodeError, ValueError):
        pass
    for cand in _iter_json_objects(text):
        try:
            got = _coerce_scores(json.loads(cand))
        except (json.JSONDecodeError, ValueError):
            got = None
        if got:
            return got
    return None


def _resolve_shot_intent(ep_dir: Path, shot_id: str) -> tuple[str | None, str | None, list[str], dict[str, Any]]:
    sb_path = ep_dir / "storyboard.json"
    if not sb_path.is_file():
        return None, None, [], {}
    try:
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None, None, [], {}
    for shot in sb.get("shots", []) or []:
        if isinstance(shot, dict) and shot.get("id") == shot_id:
            purpose = str(shot.get("narrative_purpose") or "").strip() or None
            role = str(shot.get("shot_group_role") or "").strip() or None
            props = [str(p).strip() for p in (shot.get("props") or []) if isinstance(p, str) and p.strip()]
            phys = shot.get("physics") if isinstance(shot.get("physics"), dict) else {}
            return purpose, role, props, phys
    return None, None, [], {}


def _build_message(
    *,
    shot_id: str,
    characters: list[str],
    prompt: str,
    duration: int,
    thr: float,
    narrative_purpose: str | None = None,
    shot_group_role: str | None = None,
    props: list[str] | None = None,
    physics_spec: dict[str, Any] | None = None,
    checks: dict[str, Any] | None = None,
) -> str:
    chars = ", ".join(characters) if characters else "no specified characters (cast_match: undeclared characters should not appear)"
    intent_bits = []
    if narrative_purpose:
        intent_bits.append(f"Narrative purpose: {narrative_purpose}.")
    if shot_group_role:
        intent_bits.append(f"Shot group role: {shot_group_role}.")
    if props:
        intent_bits.append(f"Expected props: {', '.join(props)}.")
    if checks:
        intent_bits.append("Report violated family IDs in physics_violations (empty list if none).")
        for fid, rule in checks.items():
            intent_bits.append(f"[{fid}] {rule['video_check']} On violation cap {rule['veto_axis']} at {rule['veto_max_score']}.")
    if physics_spec:
        intent_bits.append(f"Explicit shot.physics contract: {json.dumps(physics_spec, ensure_ascii=False)}.")
    extra_fields = ", physics_violations" if checks else ""
    intent_prefix = (" " + " ".join(intent_bits)) if intent_bits else ""
    return (
        f"Score this video on 6 axes (0-10). Output strict JSON: "
        f"{{logic, proportion, physics, style, cast_match, dialog_attribution, critique, verdict{extra_fields}}}. "
        f"Threshold {thr:g} (six-axis average >= threshold -> ACCEPT, else REJECT). "
        f"Video duration ~{duration}s. Shot {shot_id}. Expected characters: {chars}.{intent_prefix} "
        f"Shot content and dialog (from storyboard prompt): {prompt}"
    )


def _apply_physics_veto(breakdown, violations, checks):
    for fid in violations:
        if fid not in checks:
            raise ValueError(f"Unknown physics violation {fid}")
        rule = checks[fid]
        axis = rule["veto_axis"]
        breakdown[axis] = min(breakdown[axis], rule["veto_max_score"])


def score_clip(
    profile: ModelProfile,
    *,
    ep_dir: Path,
    shot_id: str,
    version: int,
    video_path: Path,
    characters: list[str] | None,
    prompt: str,
    duration: int,
    narrative_purpose: str | None = None,
    shot_group_role: str | None = None,
) -> dict[str, Any] | None:
    if not review_enabled():
        return None

    char_list = characters or []
    thr = threshold()
    ts = datetime.now(timezone.utc).isoformat()
    reviews_dir = ep_dir / "reviews"
    reviews_dir.mkdir(parents=True, exist_ok=True)

    def _finalize(rev: dict[str, Any]) -> dict[str, Any]:
        rev.setdefault("shot_id", shot_id)
        rev.setdefault("version", version)
        rev.setdefault("ts", ts)
        rev.setdefault("threshold", thr)
        try:
            (reviews_dir / f"{shot_id}-ver{version}.json").write_text(
                json.dumps(rev, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as e:
            print(f"warn: could not write review sidecar for {shot_id} v{version}: {e}", file=sys.stderr)
        return rev

    if not _RUBRIC.exists():
        return _finalize({"score": None, "verdict": "ERROR", "error": f"rubric not found at {_RUBRIC}"})
    if not Path(video_path).exists():
        return _finalize({"score": None, "verdict": "ERROR", "error": f"clip not found at {video_path}"})

    portraits, missing = _resolve_cast_portraits(ep_dir, char_list)
    if missing:
        print(f"warn: review {shot_id} v{version}: no cast reference image for {missing}", file=sys.stderr)

    os.environ["VIRAL_PHASE"] = "review"
    os.environ["VIRAL_SHOT"] = shot_id
    os.environ["VIRAL_ATTEMPT"] = str(version)

    provider = get_provider(profile.provider)
    model_override = _omni_model_override()
    rubric_text = _RUBRIC.read_text(encoding="utf-8")
    sb_purpose, sb_role, sb_props, sb_phys = _resolve_shot_intent(ep_dir, shot_id)
    plan_file = ep_dir / "physics_plan.json"
    checks = json.loads(plan_file.read_text(encoding="utf-8"))["shots"][shot_id]["checks"] if plan_file.is_file() else {}
    message = _build_message(
        checks=checks,
        shot_id=shot_id,
        characters=char_list,
        prompt=prompt,
        duration=duration,
        thr=thr,
        narrative_purpose=narrative_purpose or sb_purpose,
        shot_group_role=shot_group_role or sb_role,
        props=sb_props,
        physics_spec=sb_phys,
    )
    timeout = settings.review_timeout_s()

    req_payload = {
        "shot_id": shot_id,
        "model": model_override,
        "system": rubric_text,
        "message": message,
        "video_path": str(Path(video_path).resolve()),
        "images": [str(p.resolve()) for p in portraits],
        "timeout": timeout,
    }
    try:
        res = provider.invoke_service(profile, "review", req_payload)
    except subprocess.TimeoutExpired:
        return _finalize(dict(score=None, verdict="ERROR", error=f"omni review timed out after {timeout}s"))
    except RuntimeError as exc:
        return _finalize(dict(score=None, verdict="ERROR", error=str(exc)))
    stdout = str(res.get("text") or "")
    parsed = parse_omni_output(stdout)
    if parsed:
        breakdown = parsed["breakdown"]
        try:
            _apply_physics_veto(breakdown, parsed["physics_violations"], checks)
        except ValueError as exc:
            return _finalize(dict(score=None, verdict="ERROR", error=str(exc)))
        score = round(sum(breakdown.values()) / len(AXES), 2)
        vetoed_axes = [k for k, v in breakdown.items() if v <= _veto_floor()]
        verdict = "REJECT" if parsed["physics_violations"] or vetoed_axes or score < thr else "ACCEPT"
        return _finalize(
            {
                "score": score,
                "breakdown": breakdown,
                "verdict": verdict,
                "physics_violations": parsed["physics_violations"],
                "model_verdict": parsed.get("verdict") or None,
                "critique": parsed.get("critique", ""),
                "vetoed_axes": vetoed_axes if vetoed_axes else None,
            }
        )
    last_err = f"could not parse 6-axis JSON from omni output: {stdout[-400:].strip()}"

    return _finalize({"score": None, "verdict": "ERROR", "error": last_err})


def execute_review(profile: ModelProfile | None, **kwargs: Any) -> dict[str, Any]:
    if profile is None or profile.provider == "agent":
        return dict(verdict="PENDING", score=None)
    req = ServiceRequest("review", kwargs)
    req.validate()
    if profile.key in ("omni", "arkcli_review"):
        data = score_clip(profile, **kwargs) or dict(verdict="PENDING", score=None)
    else:
        data = get_provider(profile.provider).invoke_service(profile, "review", kwargs)
        req.verify(data)
    return data if data.get("verdict") in ("PENDING", "ERROR") else validate_review(data)
