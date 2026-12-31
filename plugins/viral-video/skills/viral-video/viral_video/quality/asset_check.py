"""Deterministic three-pillar asset gate (cast / movie-set / props) and media sourcing validator.

Runs automatically before `viral <PROJECT> compile` and `viral <PROJECT> render`
(and standalone via `viral <PROJECT> asset-check`). Source-agnostic: accepts both
real web-sourced media prepared via `viral <PROJECT> media` and AI-generated
reference sheets via `viral <PROJECT> run image`.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from viral_video.domain import physics
from viral_video.storage import physics_store

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

PILLARS = (
    ("cast", "cast.json", "cast.md"),
    ("movie-set", "movie_set.json", "set.md"),
    ("props", "props.json", "prop.md"),
)

_NEG_PERSON_RE = re.compile(
    r"(?:无人[^\n，。；、,.;]*|无人物[^\n，。；、,.;]*|没有人物[^\n，。；、,.;]*|"
    r"no\s+(?:people|person|characters?|humans?)\b[^,.;\n]*|nobody\b[^,.;\n]*)",
    re.IGNORECASE,
)

_PERSON_PATTERNS = (
    re.compile(
        r"(?:约)?(?:[一二三四五六七八九十百\d]{1,3})\s*岁(?:的|左右)?[^\n，。；,.;]{0,28}"
        r"(?:男|女|人|青年|中年|老人|老者|少年|少女|女孩|男孩|女士|先生|董事|合规官|高管|领袖|总裁|主播|专家|工程师|医生|厨师|老师|学生|工人|记者)"
    ),
    re.compile(
        r"(?:一位|一名|两位|两名|几位|数位|多位)[^\n，。；,.;]{0,28}"
        r"(?:男性|女性|男子|女子|老人|青年|女孩|男孩|女士|先生|独立董事|男董事|女董事|董事|首席合规官|合规官|高管|科技领袖|领袖|CEO|主播|医生|记者|工程师|员工|交易员)"
    ),
    re.compile(
        r"\b\d{1,2}-year-old\s+(?:man|woman|male|female|boy|girl|person|executive|director|ceo|officer|host)\b",
        re.IGNORECASE,
    ),
)

VALID_MEDIA_TYPES = {"image", "video", "audio"}
VALID_SOURCING_STRATEGIES = {
    "user_attachment",
    "real_direct",
    "real_photo_to_video",
    "real_ref_to_ai",
    "ai_generated",
    "ai_fallback",
}
REAL_STRATEGIES = {"user_attachment", "real_direct", "real_photo_to_video", "real_ref_to_ai"}
_REAL_MEDIA_PROMPT_CUE_RE = re.compile(
    r"(?:实拍|航拍|真实照片|真实视频|真实素材|真实画面|历史影像|历史照片|档案影像|新闻画面|现场实录|原声实录|真实录音|\breal\s+(?:footage|photos?|aerial|recording)\b)",
    re.IGNORECASE,
)


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_local_path(proj_dir: Path, raw_path: str) -> Path:
    p = Path(raw_path)
    if p.is_absolute():
        return p
    cand_ws = proj_dir.parent.parent / p
    if cand_ws.exists():
        return cand_ws
    return proj_dir / p


def _check_media_sourcing(proj_dir: Path, plan: dict, allow_empty: bool) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    ms_path = proj_dir / "media_sources.json"
    info: dict[str, Any] = {
        "manifest_exists": ms_path.exists(),
        "decisions_count": 0,
        "by_strategy": {},
        "requires_real_media_check": False,
    }

    primary = str(plan.get("primary") or "")
    secondary = plan.get("secondary") or []
    is_doc_mode = primary == "documentary" or (isinstance(secondary, list) and "documentary" in secondary)

    prompt_path = proj_dir / "initialPrompt.md"
    prompt_text = ""
    if prompt_path.exists():
        try:
            prompt_text = prompt_path.read_text(encoding="utf-8")
        except OSError:
            prompt_text = ""
    prompt_cue = _REAL_MEDIA_PROMPT_CUE_RE.search(prompt_text)
    requires_real_check = bool(is_doc_mode or prompt_cue)
    info["requires_real_media_check"] = requires_real_check
    if prompt_cue:
        info["prompt_real_cue"] = prompt_cue.group(0)

    ms = _load_json(ms_path)
    if ms is None:
        if not allow_empty:
            errors.append(
                f"Missing {ms_path.name}. Before compiling/rendering, evaluate real media vs AI generation "
                f"per references/media_sourcing.md and record `sourcing_decisions` in {ms_path}."
            )
        return errors, warnings, info

    if not isinstance(ms, dict):
        errors.append(f"{ms_path} must be a JSON object.")
        return errors, warnings, info

    decisions = ms.get("sourcing_decisions")
    if not isinstance(decisions, list) or not decisions:
        if not allow_empty:
            errors.append(
                f"{ms_path.name} is missing a non-empty `sourcing_decisions` array. "
                f"Record per-asset/modality (image/video/audio) real-vs-AI sourcing decisions per references/media_sourcing.md."
            )
        return errors, warnings, info

    info["decisions_count"] = len(decisions)
    strategy_counts: dict[str, int] = {}

    for idx, item in enumerate(decisions, 1):
        if not isinstance(item, dict):
            errors.append(f"media_sources.json sourcing_decisions[{idx}] must be an object.")
            continue
        target = str(item.get("target") or "").strip()
        mtype = str(item.get("media_type") or "").strip()
        strat = str(item.get("strategy") or "").strip()
        reason = str(item.get("reason") or "").strip()

        if not target:
            errors.append(f"sourcing_decisions[{idx}] is missing `target`.")
        if mtype not in VALID_MEDIA_TYPES:
            errors.append(
                f"sourcing_decisions[{idx}] ({target or '?'}) has invalid `media_type`={mtype!r}; "
                f"expected one of {sorted(VALID_MEDIA_TYPES)}."
            )
        if strat not in VALID_SOURCING_STRATEGIES:
            errors.append(
                f"sourcing_decisions[{idx}] ({target or '?'}) has invalid `strategy`={strat!r}; "
                f"expected one of {sorted(VALID_SOURCING_STRATEGIES)}."
            )
            continue
        if not reason:
            errors.append(f"sourcing_decisions[{idx}] ({target or '?'}) must include a non-empty `reason`.")

        strategy_counts[strat] = strategy_counts.get(strat, 0) + 1

        if strat in REAL_STRATEGIES:
            raw_local = str(item.get("local_path") or "").strip()
            if not raw_local:
                errors.append(f"sourcing_decisions[{idx}] ({target}) uses `{strat}` but is missing `local_path`.")
            elif not _resolve_local_path(proj_dir, raw_local).exists():
                errors.append(f"sourcing_decisions[{idx}] ({target}) `local_path` does not exist on disk: {raw_local}")
            if strat != "user_attachment":
                src_url = str(item.get("source_url") or "").strip()
                if not src_url:
                    errors.append(f"sourcing_decisions[{idx}] ({target}) uses `{strat}` but is missing `source_url`.")
        elif strat == "ai_fallback":
            queries = item.get("search_queries")
            fb_reason = str(item.get("fallback_reason") or "").strip()
            if not isinstance(queries, list) or not any(str(q).strip() for q in queries):
                errors.append(
                    f"sourcing_decisions[{idx}] ({target}) uses `ai_fallback` without non-empty `search_queries` "
                    f"documenting what real-media searches were attempted."
                )
            if not fb_reason:
                errors.append(f"sourcing_decisions[{idx}] ({target}) uses `ai_fallback` without a non-empty `fallback_reason`.")

    info["by_strategy"] = strategy_counts
    real_n = sum(strategy_counts.get(k, 0) for k in REAL_STRATEGIES)
    fallback_n = strategy_counts.get("ai_fallback", 0)
    na_reason = str(ms.get("real_media_not_applicable_reason") or "").strip()

    if requires_real_check and real_n == 0 and fallback_n == 0 and not na_reason:
        trigger = f"prompt requested {prompt_cue.group(0)!r}" if prompt_cue else "creative_plan uses documentary mode"
        errors.append(
            f"Real-media sourcing check failed ({trigger}), yet media_sources.json contains zero real-media entries "
            f"and zero documented `ai_fallback` attempts. Search for clean watermark-free real photos/video/audio first "
            f"(prepare via `viral <PROJECT> media`), or document actual search attempts via `strategy: 'ai_fallback'` with "
            f"`search_queries` + `fallback_reason` (or set top-level `real_media_not_applicable_reason` if no "
            f"photographable real-world subject exists). See references/media_sourcing.md."
        )
    elif primary == "educational" and real_n == 0 and fallback_n == 0 and not na_reason:
        warnings.append(
            "Educational project uses 100% ai_generated assets with no real-media entries; confirm whether real "
            "landmarks, archival photos, or real footage should be sourced per references/media_sourcing.md."
        )

    return errors, warnings, info


def _dir_entities(parent: Path) -> dict[str, Path]:
    if not parent.exists():
        return {}
    return {
        child.name: child
        for child in sorted(parent.iterdir(), key=lambda p: p.name)
        if child.is_dir() and not child.name.startswith(".")
    }


def _folder_images(folder: Path) -> list[Path]:
    return [f for f in sorted(folder.iterdir(), key=lambda p: p.name) if f.is_file() and f.suffix.lower() in IMAGE_EXTS]


def _load_shots(ep_dir: Path, stage: str = "check") -> list[dict]:
    scenes_dir = ep_dir / "scenes"
    scene_files = sorted(scenes_dir.glob("scene-*.json")) if scenes_dir.exists() else []
    shots: list[dict] = []
    if stage == "compile" and not scene_files:
        raise ValueError("No scene sources")
    if scene_files and stage != "render":
        for sf in scene_files:
            data = _load_json(sf)
            if isinstance(data, dict):
                sc_set = (data.get("scene") or {}).get("set_id")
                for sh in data.get("shots") or []:
                    if isinstance(sh, dict):
                        item = dict(sh)
                        item.setdefault("_scene_set_id", sc_set)
                        shots.append(item)
        return shots
    sb = _load_json(ep_dir / "storyboard.json")
    if isinstance(sb, dict):
        sc_sets = {sc.get("id"): sc.get("set_id") for sc in (sb.get("scenes") or []) if isinstance(sc, dict)}
        for sh in sb.get("shots") or []:
            if isinstance(sh, dict):
                item = dict(sh)
                item.setdefault("_scene_set_id", sc_sets.get(sh.get("scene")))
                shots.append(item)
    return shots


def _prompt_has_concrete_person(prompt: str) -> str | None:
    cleaned = _NEG_PERSON_RE.sub("", prompt or "")
    for pat in _PERSON_PATTERNS:
        m = pat.search(cleaned)
        if m:
            return m.group(0)
    return None


def check_project(proj_dir: Path, episode: str = "episode-001", stage: str = "compile") -> tuple[list[str], list[str], dict]:
    proj_dir = proj_dir.resolve()
    ep_name = episode if episode.startswith("episode-") else f"episode-{episode}"
    ep_dir = proj_dir / ep_name

    errors: list[str] = []
    warnings: list[str] = []

    plan = _load_json(proj_dir / "creative_plan.json") or {}
    allow_empty = plan.get("allow_empty_assets") is True
    allow_reason = str(plan.get("allow_empty_assets_reason") or "").strip()
    phys_rules, _ = physics_store.load_merged_rules(proj_dir)

    counts: dict[str, int] = {}
    for folder_name, manifest_name, md_name in PILLARS:
        disk_all = {**_dir_entities(proj_dir / folder_name), **_dir_entities(ep_dir / folder_name)}
        manifest_path = ep_dir / manifest_name
        manifest = _load_json(manifest_path)
        if manifest is None:
            if disk_all:
                errors.append(
                    f"Missing {manifest_name} while {folder_name}/ has {len(disk_all)} folder(s): "
                    f"{sorted(disk_all)}. Run `viral <PROJECT> scaffold manifests`."
                )
            manifest = {}
        elif not isinstance(manifest, dict):
            errors.append(f"Invalid JSON object in {manifest_path}")
            manifest = {}

        counts[folder_name] = len(manifest)

        unsynced = sorted(set(disk_all) - set(manifest))
        if unsynced:
            errors.append(
                f"{folder_name}/ folder(s) not indexed in {manifest_name}: {unsynced}. "
                f"Run `viral <PROJECT> scaffold manifests`."
            )

        for name, entry in manifest.items():
            if not isinstance(entry, dict):
                errors.append(f"{manifest_name}[{name!r}] must be an object")
                continue
            imgs = entry.get("images") or []
            existing_imgs = [p for p in imgs if Path(p).exists()]
            if not existing_imgs:
                folder = disk_all.get(name)
                if folder and _folder_images(folder):
                    errors.append(f"{manifest_name}[{name!r}] has stale image paths; re-run `viral <PROJECT> scaffold manifests`.")
                else:
                    errors.append(
                        f"{folder_name}/{name} has no reference image on disk. "
                        f"Add a prepared real photo (`viral <PROJECT> media image`) or generate one (`viral <PROJECT> run image`) "
                        f"and run `viral <PROJECT> scaffold manifests`."
                    )
            md_path = entry.get("md_path")
            if not md_path or not Path(md_path).exists():
                warnings.append(f"{folder_name}/{name} is missing its description card ({md_name}).")
            elif folder_name == "props":
                try:
                    md_text = Path(md_path).read_text(encoding="utf-8")
                except OSError:
                    md_text = ""
                if physics.detect_directional_props({"props": [name], "prompt": md_text}, rules=phys_rules):
                    orient_meta = physics.parse_prop_frontmatter(md_text)
                    if not orient_meta and not physics.has_orientation_spec(md_text):
                        warnings.append(
                            f"props/{name} appears to be a directional/interactive prop; document "
                            "`interaction_surface` and `back_surface` in prop.md to prevent 180-degree reversed renders."
                        )

    total_entities = sum(counts.values())
    if total_entities == 0:
        if allow_empty:
            if not allow_reason:
                errors.append("creative_plan.json sets allow_empty_assets=true but is missing a non-empty allow_empty_assets_reason.")
        else:
            errors.append(
                "All three asset libraries are empty (cast=0, movie-set=0, props=0). "
                "Do not skip cast/movie-set/props to draw standalone storyboard-panels only. "
                "Populate at least the relevant pillars via real web media (`viral <PROJECT> media image`) "
                "and/or standard reference sheets (`viral <PROJECT> scaffold cast|set|prop` + `viral <PROJECT> run image`), "
                "then run `viral <PROJECT> scaffold manifests`. "
                "(For genuinely pure-abstract videos with zero people/sets/props, set "
                "`allow_empty_assets: true` and `allow_empty_assets_reason` in creative_plan.json.)"
            )

    shots = _load_shots(ep_dir, stage)
    if not shots and stage != "check":
        errors.append("No shots for " + stage)
    if shots:
        bound_cast = 0
        bound_sets = 0
        bound_props = 0
        unbound_person_shots: list[str] = []

        for sh in shots:
            sid = str(sh.get("id") or "<unknown>")
            chars = sh.get("characters") or []
            props = sh.get("props") or []
            eff_set = sh.get("set_id")
            if eff_set is None:
                eff_set = sh.get("_scene_set_id")

            if chars:
                bound_cast += 1
            if eff_set:
                bound_sets += 1
            if props:
                bound_props += 1

            if not chars and not allow_empty:
                hit = _prompt_has_concrete_person(str(sh.get("prompt") or ""))
                if hit:
                    unbound_person_shots.append(f"{sid} (matched {hit!r})")

        if unbound_person_shots:
            errors.append(
                "Shot prompt(s) depict concrete human characters but declare `characters: []`: "
                + ", ".join(unbound_person_shots)
                + ". Add the character(s) to `cast/<name>/` (real photo via `viral <PROJECT> media image` or AI sheet via "
                "`viral <PROJECT> run image`), run `viral <PROJECT> scaffold manifests`, and bind `characters` in scenes/scene-*.json."
            )

        if total_entities > 0 and (bound_cast + bound_sets + bound_props) == 0:
            errors.append(
                f"Asset libraries contain {total_entities} item(s) ({counts}) but zero shots bind "
                f"`characters`, `set_id`, or `props` in scenes/scene-*.json. Bind the assets so reference rendering "
                f"and viewer.html stay consistent."
            )

    src_errors, src_warnings, sourcing_info = _check_media_sourcing(proj_dir, plan, allow_empty)
    errors.extend(src_errors)
    warnings.extend(src_warnings)

    summary = {
        "project": str(proj_dir),
        "episode": ep_name,
        "stage": stage,
        "counts": counts,
        "sourcing": sourcing_info,
        "passed": not errors,
    }
    return errors, warnings, summary


def run_cli(project: Path, episode: str, argv: list[str] | tuple[str, ...]) -> int:
    ap = argparse.ArgumentParser(description="Validate three-pillar assets and media sourcing decisions.")
    ap.add_argument("--stage", choices=["check", "compile", "render"], default="check")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(list(argv))
    errors, warnings, summary = check_project(project, episode=episode, stage=args.stage)
    if args.json:
        print(json.dumps({**summary, "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    else:
        for w in warnings:
            print(f"WARN: {w}", file=sys.stderr)
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        if not errors:
            print(f"OK: {project.name}/{summary['episode']} passed asset check ({summary['counts']})")
    return 1 if errors else 0
