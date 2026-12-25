#!/usr/bin/env python3
"""Deterministic three-pillar asset gate (cast / movie-set / props) for viral-video.

Runs automatically before `spark <P> compile` and `spark <P> render` (and standalone
via `spark <P> asset-check`). Source-agnostic: accepts both real web-sourced media
prepared via media_prep.py and OpenAI-generated standard reference sheets identically.

Checks:
  1. Disk folders under <project>/{cast,movie-set,props}/ and <episode>/{cast,movie-set,props}/
     must be synced into <episode>/{cast,movie_set,props}.json (`scaffold manifests`).
  2. Every registered entity must have at least one existing image file and a card (.md).
  3. Unless creative_plan.json explicitly sets allow_empty_assets=true with a non-empty
     allow_empty_assets_reason, the project cannot proceed with all three pillars empty.
  4. Shots in scenes/scene-*.json (or storyboard.json) whose prompts depict concrete human
     characters must bind at least one character in `characters`, and when non-empty
     manifests exist, at least one shot must bind to the three-pillar assets.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}

PILLARS = (
    ("cast", "cast.json", "cast.md"),
    ("movie-set", "movie_set.json", "set.md"),
    ("props", "props.json", "prop.md"),
)

# Strip negative-absence phrases before scanning prompts for on-screen people
_NEG_PERSON_RE = re.compile(
    r"(?:无人[^\n，。；、,.;]*|无人物[^\n，。；、,.;]*|没有人物[^\n，。；、,.;]*|"
    r"no\s+(?:people|person|characters?|humans?)\b[^,.;\n]*|nobody\b[^,.;\n]*)",
    re.IGNORECASE,
)

# Concrete on-screen human depictions that require a cast binding
_PERSON_PATTERNS = (
    re.compile(r"(?:约)?(?:[一二三四五六七八九十百\d]{1,3})\s*岁(?:的|左右)?[^\n，。；,.;]{0,28}(?:男|女|人|青年|中年|老人|老者|少年|少女|女孩|男孩|女士|先生|董事|合规官|高管|领袖|总裁|主播|专家|工程师|医生|厨师|老师|学生|工人|记者)"),
    re.compile(r"(?:一位|一名|两位|两名|几位|数位|多位)[^\n，。；,.;]{0,28}(?:男性|女性|男子|女子|老人|青年|女孩|男孩|女士|先生|独立董事|男董事|女董事|董事|首席合规官|合规官|高管|科技领袖|领袖|CEO|主播|医生|记者|工程师|员工|交易员)"),
    re.compile(r"\b\d{1,2}-year-old\s+(?:man|woman|male|female|boy|girl|person|executive|director|ceo|officer|host)\b", re.IGNORECASE),
)


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _dir_entities(parent: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not parent.exists():
        return out
    for child in sorted(parent.iterdir(), key=lambda p: p.name):
        if child.is_dir() and not child.name.startswith("."):
            out[child.name] = child
    return out


def _folder_images(folder: Path) -> list[Path]:
    return [
        f for f in sorted(folder.iterdir(), key=lambda p: p.name)
        if f.is_file() and f.suffix.lower() in IMAGE_EXTS
    ]


def _load_shots(ep_dir: Path) -> list[dict]:
    scenes_dir = ep_dir / "scenes"
    scene_files = sorted(scenes_dir.glob("scene-*.json")) if scenes_dir.exists() else []
    shots: list[dict] = []
    if scene_files:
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

    counts: dict[str, int] = {}
    manifests: dict[str, dict] = {}

    for folder_name, manifest_name, md_name in PILLARS:
        disk_global = _dir_entities(proj_dir / folder_name)
        disk_ep = _dir_entities(ep_dir / folder_name)
        disk_all = {**disk_global, **disk_ep}

        manifest_path = ep_dir / manifest_name
        manifest = _load_json(manifest_path)
        if manifest is None:
            if disk_all:
                errors.append(
                    f"Missing {manifest_name} while {folder_name}/ has {len(disk_all)} folder(s): "
                    f"{sorted(disk_all)}. Run `spark <P> scaffold manifests`."
                )
            manifest = {}
        elif not isinstance(manifest, dict):
            errors.append(f"Invalid JSON object in {manifest_path}")
            manifest = {}

        manifests[folder_name] = manifest
        counts[folder_name] = len(manifest)

        # 1. Folder -> manifest sync check
        unsynced = sorted(set(disk_all) - set(manifest))
        if unsynced:
            errors.append(
                f"{folder_name}/ folder(s) not indexed in {manifest_name}: {unsynced}. "
                f"Run `spark <P> scaffold manifests`."
            )

        # 2. Manifest -> disk integrity check (works for both web-sourced & AI-generated images)
        for name, entry in manifest.items():
            if not isinstance(entry, dict):
                errors.append(f"{manifest_name}[{name!r}] must be an object")
                continue
            imgs = entry.get("images") or []
            existing_imgs = [p for p in imgs if Path(p).exists()]
            if not existing_imgs:
                folder = disk_all.get(name)
                if folder and _folder_images(folder):
                    errors.append(
                        f"{manifest_name}[{name!r}] has stale image paths; re-run `spark <P> scaffold manifests`."
                    )
                else:
                    errors.append(
                        f"{folder_name}/{name} has no reference image on disk. "
                        f"Add a prepared real photo (`media_prep.py image`) or generate one (`spark <P> image generate`) "
                        f"and run `spark <P> scaffold manifests`."
                    )
            md_path = entry.get("md_path")
            if not md_path or not Path(md_path).exists():
                warnings.append(f"{folder_name}/{name} is missing its description card ({md_name}).")

    total_entities = sum(counts.values())

    # 3. Non-empty three-pillar gate
    if total_entities == 0:
        if allow_empty:
            if not allow_reason:
                errors.append(
                    "creative_plan.json sets allow_empty_assets=true but is missing a non-empty "
                    "allow_empty_assets_reason."
                )
        else:
            errors.append(
                "All three asset libraries are empty (cast=0, movie-set=0, props=0). "
                "Do not skip cast/movie-set/props to draw standalone storyboard-panels only. "
                "Populate at least the relevant pillars via real web media (`media_prep.py image`) "
                "and/or OpenAI standard sheets (`spark <P> scaffold cast|set|prop` + `spark <P> image generate`), "
                "then run `spark <P> scaffold manifests`. "
                "(For genuinely pure-abstract videos with zero people/sets/props, set "
                "`allow_empty_assets: true` and `allow_empty_assets_reason` in creative_plan.json.)"
            )

    # 4. Scene/shot binding consistency check
    shots = _load_shots(ep_dir)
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

            # Check concrete person described in prompt without cast binding
            if not chars and not allow_empty:
                hit = _prompt_has_concrete_person(str(sh.get("prompt") or ""))
                if hit:
                    unbound_person_shots.append(f"{sid} (matched {hit!r})")

        if unbound_person_shots:
            errors.append(
                "Shot prompt(s) depict concrete human characters but declare `characters: []`: "
                + ", ".join(unbound_person_shots)
                + ". Add the character(s) to `cast/<name>/` (real photo via media_prep.py or AI sheet via "
                "`spark <P> image generate`), run `spark <P> scaffold manifests`, and bind `characters` in scenes/scene-*.json."
            )

        if total_entities > 0 and (bound_cast + bound_sets + bound_props) == 0:
            errors.append(
                f"Asset libraries contain {total_entities} item(s) ({counts}) but zero shots bind "
                f"`characters`, `set_id`, or `props` in scenes/scene-*.json. Bind the assets so HappyWan r2v "
                f"and viewer.html stay consistent."
            )

    summary = {
        "project": proj_dir.name,
        "episode": ep_name,
        "stage": stage,
        "counts": counts,
        "allow_empty_assets": allow_empty,
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }
    return errors, warnings, summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("project_dir", help="Path to projects/<P>")
    ap.add_argument("--episode", default=os.environ.get("SPARK_VIDEO_EPISODE", "001"))
    ap.add_argument("--stage", choices=["compile", "render", "check"], default="check")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args()

    errors, warnings, summary = check_project(Path(args.project_dir), episode=args.episode, stage=args.stage)
    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for w in warnings:
            print(f"[asset_check WARN] {w}", file=sys.stderr)
        for e in errors:
            print(f"[asset_check ERROR] {e}", file=sys.stderr)
        if not errors:
            c = summary["counts"]
            print(f"[asset_check OK] cast={c['cast']} movie-set={c['movie-set']} props={c['props']}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
