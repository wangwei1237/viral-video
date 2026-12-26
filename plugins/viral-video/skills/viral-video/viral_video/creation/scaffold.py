"""Project and episode template scaffolding and three-pillar manifest indexing."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from viral_video.core.context import ProductionContext

LORE_TEMPLATE = """\
---
title: "{title}"
mood_anchor: "TBD — one-line visual style anchor, appended to every shot prompt"
visual_style: "TBD — overall art direction (photoreal / cartoon / painterly / cyberpunk / ...)"
genre: "TBD"
duration_target_s: 45
forbidden:
  - gore
  - explicit content
imagery_system:
  motifs: []
  highlight_elements: []
---

# {title}

## Worldbuilding

(Describe the project's world, era, and core premise here.)

## Protagonist arc

(Each character's core drive and narrative arc.)

## Visual anchor

`mood_anchor` is appended to every shot prompt for cross-shot visual cohesion.
Example: "warm streetlamps + shallow depth of field + wet pavement reflections, 90s Hong Kong film texture"
"""

DRAMA_TEMPLATE = """\
## Scene {n} — <location> (<time of day>)

**Characters**: <characters from cast.json>
**Pacing**: <external pace> (external) + <internal pace> (internal)
**Estimated duration**: 15s
**Backstory**: <one sentence — what characters carry into this scene>

**Plot**:
<2-4 sentences. Camera-visible action only.>

**Dialogue**:
- <CharacterA>: "<dialog>"
- <CharacterB>: "<dialog>"
"""

NARRATION_TEMPLATE = """\
## Scene {n} — <location> (<time of day>)

**Type**: narration
**Characters**: <characters appearing in any beat>
**Estimated duration**: 15s
**Backstory**: <one sentence>

**Beats**:
1. **Narration**: "<concise narration beat>"
   **Visual**: <filmable action + suggested duration 4s>
2. **Dialogue**:
   - <Character>: "<line>"
   **Visual**: <filmable action + suggested duration 8s>
"""

CAST_MD_TEMPLATE = """\
---
name: "{name}"
age: "TBD"
gender: "TBD"
visual_anchor: "TBD — one-line appearance for cast reference-sheet generation"
voice_traits: "TBD"
dont:
  - "forbidden looks / wardrobe"
---

# {name}

## Personality

(A few sentences on personality, speech habits, and motivation.)

## Visual anchor

`visual_anchor` describes a full-body standing character reference sheet (front, side, back views, consistent face and wardrobe, clean neutral background, no text overlays).
"""

SET_MD_TEMPLATE = """\
---
name: "{name}"
time_of_day: "TBD — day | dusk | night | dawn"
season: "TBD"
color_grade: "TBD — cool / warm / neutral / high-contrast neon / ..."
lighting: "TBD"
weather: "TBD"
---

# {name}

## Set description

(Materials, spatial layout, key architectural elements, and lighting signature.)
"""

PROP_MD_TEMPLATE = """\
---
name: "{name}"
state: "TBD — intact / crumpled / torn / closed / open / ..."
---

# {name}

## Prop description

(Material, color, shape, scale, and distinguishing details. One folder = one narrative state.)
"""


def _scan_tier_folders(tier_dir: Path, key_files: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not tier_dir.exists():
        return out
    for sub in sorted(tier_dir.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        md = next((sub / kf for kf in key_files if (sub / kf).exists()), None)
        images = sorted(
            [str(p) for p in sub.glob("*.png")]
            + [str(p) for p in sub.glob("*.jpg")]
            + [str(p) for p in sub.glob("*.jpeg")]
            + [str(p) for p in sub.glob("*.webp")]
        )
        voices = sorted(
            [str(p) for p in sub.glob("*.mp3")]
            + [str(p) for p in sub.glob("*.wav")]
            + [str(p) for p in sub.glob("*.m4a")]
        )
        out[sub.name] = {
            "name": sub.name,
            "md_path": str(md) if md else None,
            "images": images,
            "voices": voices,
            "tier": tier_dir.parent.name if tier_dir.parent.name.startswith("episode") else "project",
        }
    return out


def build_manifests(ctx: ProductionContext, *, pillars: tuple[str, ...] = ("cast", "set", "prop")) -> dict[str, Path]:
    proj_dir = ctx.project
    ep_dir = ctx.episode
    ep_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    specs = {
        "cast": ("cast", ["cast.md", "soul.md"], "cast.json", "characters"),
        "set": ("movie-set", ["set.md"], "movie_set.json", "sets"),
        "prop": ("props", ["prop.md"], "props.json", "props"),
    }
    for key in pillars:
        folder, cards, out_name, label = specs[key]
        merged = {
            **_scan_tier_folders(proj_dir / folder, cards),
            **_scan_tier_folders(ep_dir / folder, cards),
        }
        out_path = ep_dir / out_name
        out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {out_path} ({len(merged)} {label})")
        written[key] = out_path
    return written


def run_scaffold(ctx: ProductionContext, argv: list[str] | tuple[str, ...]) -> int:
    proj_dir = ctx.project
    ep_dir = ctx.episode
    proj_name = proj_dir.name

    ap = argparse.ArgumentParser(description="Scaffold episode folders, cards, and three-pillar manifests.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ep = sub.add_parser("episode")
    p_ep.add_argument("--init", action="store_true")

    p_lore = sub.add_parser("lore")
    p_lore.add_argument("--title", default=None)
    p_lore.add_argument("--force", action="store_true")

    p_scene = sub.add_parser("scene")
    p_scene.add_argument("--num", required=True, type=int)
    p_scene.add_argument("--mode", choices=["drama", "narration"], default="drama")
    p_scene.add_argument("--force", action="store_true")

    p_cast = sub.add_parser("cast")
    p_cast.add_argument("--name", required=True)
    p_cast.add_argument("--episode", action="store_true")
    p_cast.add_argument("--fork", action="store_true")
    p_cast.add_argument("--drop-portraits", action="store_true")
    p_cast.add_argument("--force", action="store_true")

    p_set = sub.add_parser("set")
    p_set.add_argument("--name", required=True)
    p_set.add_argument("--episode", action="store_true")
    p_set.add_argument("--force", action="store_true")

    p_prop = sub.add_parser("prop")
    p_prop.add_argument("--name", required=True)
    p_prop.add_argument("--episode", action="store_true")
    p_prop.add_argument("--force", action="store_true")

    for name in ("cast-init", "set-init", "prop-init", "manifests", "mood-anchor"):
        sub.add_parser(name)

    args = ap.parse_args(list(argv))

    if args.cmd == "episode":
        for folder in ("scenes", "clips", "frames", "reviews", "logs", "final", "cast", "movie-set", "props"):
            (ep_dir / folder).mkdir(parents=True, exist_ok=True)
        for folder in ("cast", "movie-set", "props", "bgm"):
            (proj_dir / folder).mkdir(parents=True, exist_ok=True)
        print(f"scaffold ready at {ep_dir}/")
        return 0

    if args.cmd == "lore":
        proj_dir.mkdir(parents=True, exist_ok=True)
        lore = proj_dir / "lore.md"
        if lore.exists() and not args.force:
            print(f"{lore} already exists. Use --force to overwrite.", file=sys.stderr)
            return 1
        lore.write_text(LORE_TEMPLATE.format(title=args.title or proj_name), encoding="utf-8")
        print(f"wrote {lore} — edit mood_anchor before drafting scenes")
        return 0

    if args.cmd == "mood-anchor":
        lore = proj_dir / "lore.md"
        if lore.exists():
            text = lore.read_text(encoding="utf-8")
            if text.startswith("---"):
                try:
                    end = text.index("---", 3)
                    for line in text[3:end].splitlines():
                        line = line.strip()
                        if line.startswith("mood_anchor:"):
                            val = line.split(":", 1)[1].strip().strip('"')
                            print(val, end="")
                            break
                except ValueError:
                    pass
        return 0

    if args.cmd == "scene":
        (ep_dir / "scenes").mkdir(parents=True, exist_ok=True)
        f = ep_dir / "scenes" / f"scene-{int(args.num):02d}.md"
        if f.exists() and not args.force:
            print(f"{f} already exists. Use --force to overwrite.", file=sys.stderr)
            return 1
        tpl = NARRATION_TEMPLATE if args.mode == "narration" else DRAMA_TEMPLATE
        f.write_text(tpl.format(n=int(args.num)), encoding="utf-8")
        print(f"wrote {f}")
        return 0

    if args.cmd == "cast":
        if args.fork:
            src = proj_dir / "cast" / args.name
            dst = ep_dir / "cast" / args.name
            if not src.exists():
                print(f"ERROR: project cast {src} does not exist", file=sys.stderr)
                return 2
            if dst.exists() and not args.force:
                print(f"{dst} already exists. Use --force to overwrite.", file=sys.stderr)
                return 1
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            if args.drop_portraits:
                for ext in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
                    for img in dst.glob(ext):
                        img.unlink()
                print(f"  dropped cast reference images from {dst}/")
            print(f"forked {src} -> {dst}")
            print(f"  next: generate/edit reference image into {dst}/ and run `viral {proj_name} scaffold manifests`")
            return 0
        base = ep_dir if args.episode else proj_dir
        target_dir = base / "cast" / args.name
        target_dir.mkdir(parents=True, exist_ok=True)
        md = target_dir / "cast.md"
        if md.exists() and not args.force:
            print(f"{md} already exists. Use --force to overwrite.", file=sys.stderr)
            return 1
        md.write_text(CAST_MD_TEMPLATE.format(name=args.name), encoding="utf-8")
        print(f"scaffolded {target_dir}/ (next: add reference image and run `viral {proj_name} scaffold manifests`)")
        return 0

    if args.cmd == "set":
        base = ep_dir if args.episode else proj_dir
        target_dir = base / "movie-set" / args.name
        target_dir.mkdir(parents=True, exist_ok=True)
        md = target_dir / "set.md"
        if md.exists() and not args.force:
            print(f"{md} already exists. Use --force to overwrite.", file=sys.stderr)
            return 1
        md.write_text(SET_MD_TEMPLATE.format(name=args.name), encoding="utf-8")
        print(f"scaffolded {target_dir}/ (next: add reference image and run `viral {proj_name} scaffold manifests`)")
        return 0

    if args.cmd == "prop":
        base = ep_dir if args.episode else proj_dir
        target_dir = base / "props" / args.name
        target_dir.mkdir(parents=True, exist_ok=True)
        md = target_dir / "prop.md"
        if md.exists() and not args.force:
            print(f"{md} already exists. Use --force to overwrite.", file=sys.stderr)
            return 1
        md.write_text(PROP_MD_TEMPLATE.format(name=args.name), encoding="utf-8")
        print(f"scaffolded {target_dir}/ (next: add reference image and run `viral {proj_name} scaffold manifests`)")
        return 0

    if args.cmd == "cast-init":
        build_manifests(ctx, pillars=("cast",))
        return 0
    if args.cmd == "set-init":
        build_manifests(ctx, pillars=("set",))
        return 0
    if args.cmd == "prop-init":
        build_manifests(ctx, pillars=("prop",))
        return 0
    if args.cmd == "manifests":
        build_manifests(ctx, pillars=("cast", "set", "prop"))
        return 0

    return 0
