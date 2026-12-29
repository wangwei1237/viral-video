"""
viewer.py — emit a self-contained offline viewer.html for one episode.

Walks <project>/ and <episode>/ artifacts (creative_plan, production.db
receipts/inspections/events, media_sources, storyboard-panels animatic,
cast/sets/props, shots/reviews, model calls, master cuts, and delivery folders)
and renders a single offline HTML page. All media is referenced via relative
paths — no files are copied.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import urllib.parse
from pathlib import Path

from viral_video.core.context import ProductionContext, current, normalize_episode_id, resolve_projects_dir
from viral_video.core.settings import SKILL_ROOT as _SKILL_ROOT, auto_viewer, safe_workspace_path
from viral_video.core.version import VERSION

_HERE = Path(__file__).resolve().parent


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}


# ---------- helpers ---------------------------------------------------------


def _rel(target: Path, base: Path) -> str:
    """Relative URL path from base dir to target. URL-encoded."""
    try:
        rel = os.path.relpath(target, base)
    except ValueError:
        rel = str(target)
    return urllib.parse.quote(rel.replace(os.sep, "/"), safe="/")


def _resolve_local_file(raw: str | Path | None, ep_dir: Path, proj_dir: Path) -> Path | None:
    """Resolve an absolute or relative project/workspace path to an existing file."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    if s.startswith("@project"):
        s = str(proj_dir.resolve()) + s[len("@project"):]
    p = Path(s)
    if p.is_absolute():
        return p if p.exists() else None
    for base in (ep_dir, proj_dir, proj_dir.parent, proj_dir.parent.parent, Path.cwd()):
        cand = base / p
        if cand.exists():
            return cand.resolve()
    return None


def _rel_if_exists(raw: str | Path | None, ep_dir: Path, proj_dir: Path) -> str | None:
    p = _resolve_local_file(raw, ep_dir, proj_dir)
    return _rel(p, ep_dir) if p else None


def _read_text(p: Path) -> str | None:
    try:
        return p.read_text(encoding="utf-8")
    except Exception:
        return None


def _load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _sorted_dir(p: Path) -> list[Path]:
    try:
        return sorted(p.iterdir(), key=lambda x: x.name)
    except FileNotFoundError:
        return []


def _strip_frontmatter(md: str) -> tuple[dict, str]:
    """Extract a simple YAML-ish front matter (--- key: value ---) prefix."""
    fm: dict = {}
    body = md
    if md.startswith("---"):
        end = md.find("\n---", 3)
        if end > 0:
            block = md[3:end].strip()
            body = md[end + 4:].lstrip("\n")
            for line in block.splitlines():
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("-"):
                    continue
                if ":" in line:
                    k, v = line.split(":", 1)
                    val = v.strip().strip('"').strip("'")
                    if val:
                        fm[k.strip()] = val
    return fm, body


def _decode_project_paths(value, proj_root: str):
    if isinstance(value, str):
        return proj_root + value[len("@project"):] if value == "@project" or value.startswith("@project/") else value
    if isinstance(value, list):
        return [_decode_project_paths(x, proj_root) for x in value]
    if isinstance(value, dict):
        return {_decode_project_paths(k, proj_root): _decode_project_paths(v, proj_root) for k, v in value.items()}
    return value


def _path_source(path: Path, proj_dir: Path) -> str:
    try:
        return str(path.relative_to(proj_dir.parent))
    except ValueError:
        return str(path)


# ---------- 3.0 SQLite read-only collector ----------------------------------


def _read_production_db(proj_dir: Path, ep_norm: str) -> dict:
    """Read receipts, inspections, and events from production.db in read-only mode."""
    result = {"exists": False, "receipts": {}, "inspections": [], "events": []}
    db_path = proj_dir / "production.db"
    if not db_path.is_file():
        return result
    proj_root = str(proj_dir.resolve())
    try:
        conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error:
        return result
    try:
        result["exists"] = True
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "receipts" in tables:
            for stage, raw in conn.execute(
                "SELECT stage, data FROM receipts WHERE episode=?", (ep_norm,)
            ):
                try:
                    result["receipts"][stage] = _decode_project_paths(json.loads(raw), proj_root)
                except Exception:
                    pass
        if "inspections" in tables:
            for seq, stage, status, raw, created in conn.execute(
                "SELECT seq, stage, status, body, created FROM inspections WHERE episode=? ORDER BY seq",
                (ep_norm,),
            ):
                try:
                    body = _decode_project_paths(json.loads(raw), proj_root)
                except Exception:
                    body = {}
                result["inspections"].append({
                    "seq": seq,
                    "stage": stage,
                    "status": status,
                    "attempt": body.get("attempt"),
                    "id": body.get("id"),
                    "created": created,
                    "files": body.get("files") or [],
                    "decision": body.get("decision"),
                })
        if "events" in tables:
            for ts, shot, provider, stage, raw in conn.execute(
                "SELECT ts, shot, provider, stage, data FROM events WHERE episode=? ORDER BY rowid",
                (ep_norm,),
            ):
                try:
                    detail = _decode_project_paths(json.loads(raw), proj_root)
                except Exception:
                    detail = {}
                result["events"].append({
                    "time": ts,
                    "shot": shot,
                    "provider": provider,
                    "stage": stage,
                    "detail": detail,
                })
    except sqlite3.Error:
        pass
    finally:
        conn.close()
    return result


def _workflow_order(plan: dict | None) -> list[list[str]]:
    if not isinstance(plan, dict):
        return []
    primary = plan.get("primary")
    if not primary:
        return []
    mode_file = _SKILL_ROOT / "modes" / str(primary) / "workflow.json"
    if mode_file.is_file():
        data = _load_json(mode_file)
        if isinstance(data, list):
            return data
    return []


def _collect_pipeline(proj_dir: Path, ep_dir: Path, plan: dict | None, db_data: dict) -> dict:
    """Summarize 3.0 stage order, receipts, and latest inspection per stage."""
    order = _workflow_order(plan)
    flat_stages = [s for group in order for s in group]
    receipts = db_data.get("receipts") or {}
    inspections = db_data.get("inspections") or []

    # Also read fallback JSON files under episode/quality/*.json when db has no rows
    if not inspections and (ep_dir / "quality").is_dir():
        for f in _sorted_dir(ep_dir / "quality"):
            if f.suffix == ".json":
                row = _load_json(f)
                if isinstance(row, dict) and row.get("stage"):
                    inspections.append({
                        "stage": row["stage"],
                        "status": row.get("status"),
                        "attempt": row.get("attempt"),
                        "id": row.get("id"),
                        "created": row.get("at"),
                        "files": row.get("files") or [],
                        "decision": row.get("decision"),
                    })

    latest_by_stage: dict[str, dict] = {}
    for rec in inspections:
        st = rec.get("stage")
        if st:
            latest_by_stage[st] = rec
            if st not in flat_stages:
                flat_stages.append(st)
    for st in receipts:
        if st not in flat_stages:
            flat_stages.append(st)

    stages = []
    done_count = 0
    for st in flat_stages:
        rcpt = receipts.get(st)
        insp = latest_by_stage.get(st)
        if rcpt:
            status = "DONE"
            done_count += 1
        elif insp:
            status = str(insp.get("status") or "PENDING")
        else:
            status = "NOT_STARTED"
        stages.append({
            "stage": st,
            "status": status,
            "attempt": (insp or {}).get("attempt"),
            "file_count": len((rcpt or insp or {}).get("files") or []),
            "decision": (insp or {}).get("decision"),
            "at": (insp or {}).get("created"),
        })

    return {
        "db_exists": bool(db_data.get("exists")),
        "workflow_layers": order,
        "stages": stages,
        "done_count": done_count,
        "total_count": len(stages),
        "accepted": bool(stages) and done_count == len(stages),
        "inspection_count": len(inspections),
    }


# ---------- asset & document collectors -------------------------------------


def _collect_assets(root: Path, ep_dir: Path) -> dict[str, list[str]]:
    """Group asset URLs (relative to viewer.html) by type for one folder."""
    images, audios, videos, others = [], [], [], []
    for f in _sorted_dir(root):
        if not f.is_file() or f.name.startswith("."):
            continue
        url = _rel(f, ep_dir)
        ext = f.suffix.lower()
        if ext in IMAGE_EXTS:
            images.append(url)
        elif ext in AUDIO_EXTS:
            audios.append(url)
        elif ext in VIDEO_EXTS:
            videos.append(url)
        elif f.name not in ("cast.md", "set.md", "prop.md"):
            others.append(url)
    return {"images": images, "audios": audios, "videos": videos, "others": others}


def _collect_entities(parent: Path, ep_dir: Path, md_name: str) -> list[dict]:
    """Walk <parent>/<name>/ folders and emit cast/set/prop entries."""
    out = []
    if not parent.exists():
        return out
    for d in _sorted_dir(parent):
        if not d.is_dir() or d.name.startswith("."):
            continue
        md = _read_text(d / md_name) or ""
        fm, body = _strip_frontmatter(md)
        assets = _collect_assets(d, ep_dir)
        out.append({
            "name": d.name,
            "frontmatter": fm,
            "body": body,
            **assets,
        })
    return out


def _collect_entity_groups(
    *,
    proj_dir: Path,
    ep_dir: Path,
    folder_name: str,
    md_name: str,
    manifest_name: str,
) -> list[dict]:
    """Return non-empty asset tiers (episode-local first, then project-global)."""
    merged_manifest = ep_dir / manifest_name
    merged_manifest_src = _path_source(merged_manifest, proj_dir) if merged_manifest.exists() else None
    merged_manifest_url = _rel(merged_manifest, ep_dir) if merged_manifest.exists() else None

    groups = []
    for scope, label, root in [
        ("episode", "Episode local", ep_dir),
        ("global", "Project global", proj_dir),
    ]:
        parent = root / folder_name
        entities = _collect_entities(parent, ep_dir, md_name)
        if not entities:
            continue
        for entity in entities:
            entity["scope"] = scope
            entity["source_root"] = _path_source(parent, proj_dir)
        groups.append({
            "scope": scope,
            "label": label,
            "source_root": _path_source(parent, proj_dir),
            "source_url": _rel(parent, ep_dir) if parent.exists() else None,
            "manifest": merged_manifest_src,
            "manifest_url": merged_manifest_url,
            "entities": entities,
        })
    return groups


def _flatten_entity_groups(groups: list[dict]) -> list[dict]:
    out: list[dict] = []
    for group in groups:
        out.extend(group.get("entities", []))
    return out


def _collect_lore_sections(proj_dir: Path, ep_dir: Path) -> list[dict]:
    sections = []
    for scope, label, path in [
        ("episode", "Episode override", ep_dir / "lore.md"),
        ("global", "Project story bible", proj_dir / "lore.md"),
    ]:
        body = _read_text(path)
        if not body or not body.strip():
            continue
        sections.append({
            "scope": scope,
            "label": label,
            "source": _path_source(path, proj_dir),
            "url": _rel(path, ep_dir),
            "body": body,
        })
    return sections


def _collect_scenes(ep_dir: Path) -> list[dict]:
    out = []
    scenes_dir = ep_dir / "scenes"
    if not scenes_dir.exists():
        return out
    stems = sorted({
        p.stem for p in scenes_dir.glob("scene-*")
        if p.suffix in (".md", ".json")
    })
    for stem in stems:
        body = _read_text(scenes_dir / f"{stem}.md") or ""
        js = _load_json(scenes_dir / f"{stem}.json")
        out.append({"name": stem, "body": body, "json": js})
    return out


def _collect_media_sources(proj_dir: Path, ep_dir: Path) -> dict | None:
    """Normalize media_sources.json across 3.0 dict, media_assets dict, and legacy list forms."""
    ms_path = proj_dir / "media_sources.json"
    if not ms_path.exists():
        return None
    raw = _load_json(ms_path)
    if raw is None:
        return None

    out: dict = {
        "source": _path_source(ms_path, proj_dir),
        "topic": None,
        "real_media_not_applicable_reason": None,
        "sourcing_decisions": [],
        "verified_facts": [],
        "assets": [],
    }
    if isinstance(raw, list):
        assets_raw = raw
        decisions_raw = []
    elif isinstance(raw, dict):
        out["topic"] = raw.get("topic")
        out["real_media_not_applicable_reason"] = raw.get("real_media_not_applicable_reason")
        out["verified_facts"] = raw.get("verified_facts") if isinstance(raw.get("verified_facts"), list) else []
        decisions_raw = raw.get("sourcing_decisions") if isinstance(raw.get("sourcing_decisions"), list) else []
        assets_raw = raw.get("assets") if isinstance(raw.get("assets"), list) else (
            raw.get("media_assets") if isinstance(raw.get("media_assets"), (list, dict)) else []
        )
    else:
        return None

    for item in decisions_raw:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["local_url"] = _rel_if_exists(item.get("local_path"), ep_dir, proj_dir)
        out["sourcing_decisions"].append(entry)

    if isinstance(assets_raw, dict):
        for cat, val in assets_raw.items():
            vals = val if isinstance(val, list) else [val]
            for v in vals:
                if isinstance(v, dict):
                    entry = dict(v)
                    entry.setdefault("media_type", cat)
                    lp = v.get("local_path") or v.get("path") or v.get("file")
                    entry["local_url"] = _rel_if_exists(lp, ep_dir, proj_dir)
                    out["assets"].append(entry)
                elif isinstance(v, str) and v.strip():
                    p = _resolve_local_file(v, ep_dir, proj_dir)
                    out["assets"].append({
                        "target": _path_source(p, proj_dir) if p else v,
                        "media_type": cat,
                        "local_path": v if p else None,
                        "local_url": _rel(p, ep_dir) if p else None,
                        "note": "" if p else v,
                    })
    else:
        for item in assets_raw:
            if not isinstance(item, dict):
                continue
            entry = dict(item)
            lp = item.get("local_path") or item.get("path") or item.get("file")
            entry["local_url"] = _rel_if_exists(lp, ep_dir, proj_dir)
            out["assets"].append(entry)

    return out


def _collect_animatic(ep_dir: Path, proj_dir: Path) -> dict | None:
    """Collect storyboard-panels/panels.json + CONFIRMED marker + relative image URLs."""
    panels_dir = ep_dir / "storyboard-panels"
    manifest_path = panels_dir / "panels.json"
    if not manifest_path.exists():
        return None
    raw = _load_json(manifest_path)
    if not isinstance(raw, dict):
        return None
    confirmed = bool(raw.get("confirmed")) or (panels_dir / "CONFIRMED").is_file()
    panels = []
    by_shot: dict[str, str] = {}
    for p in raw.get("panels") or []:
        if not isinstance(p, dict):
            continue
        pid = p.get("id") or p.get("panel_id") or ""
        shots = [str(s) for s in (p.get("shots") or []) if s]
        imgs = []
        for raw_img in p.get("images") or []:
            u = _rel_if_exists(raw_img, ep_dir, proj_dir)
            if u:
                imgs.append(u)
            elif isinstance(raw_img, str) and raw_img.startswith(("http://", "https://")):
                imgs.append(raw_img)
        refs = []
        for r in p.get("reference_images") or []:
            if not isinstance(r, dict):
                continue
            refs.append({
                "kind": r.get("kind"),
                "name": r.get("name"),
                "url": _rel_if_exists(r.get("path"), ep_dir, proj_dir),
            })
        if imgs:
            for sid in shots:
                by_shot.setdefault(sid, imgs[0])
        panels.append({
            "id": pid or (shots[0] if shots else ""),
            "shots": shots,
            "images": imgs,
            "references": refs,
        })
    return {
        "confirmed": confirmed,
        "mode": raw.get("mode"),
        "model": raw.get("model"),
        "size": raw.get("size"),
        "shots_per_image": raw.get("shots_per_image"),
        "panels": panels,
        "by_shot": by_shot,
    }


def _collect_shots(
    ep_dir: Path,
    proj_dir: Path,
    storyboard: dict | None,
    sent_by_shot_ver: dict[str, str] | None = None,
    animatic_by_shot: dict[str, str] | None = None,
) -> list[dict]:
    """For each shot in storyboard order, find all clip versions + failed attempts."""
    state = _load_json(ep_dir / "shots_state.json") or {}
    clips_dir = ep_dir / "clips"
    frames_dir = ep_dir / "frames"
    reviews_dir = ep_dir / "reviews"
    sent_by_shot_ver = sent_by_shot_ver or {}
    animatic_by_shot = animatic_by_shot or {}
    report = _load_json(ep_dir / "production_report.json") or {}
    current = {r["id"]: r for r in report.get("shots", []) if isinstance(r, dict) and r.get("id")}
    registry = _load_json(ep_dir / "shot_registry.json") or {}

    scene_set_map: dict[str, str] = {}
    shot_specs: list[dict] = []
    if storyboard:
        for sc in storyboard.get("scenes", []) or []:
            if isinstance(sc, dict):
                if sc.get("id") and sc.get("set_id"):
                    scene_set_map[sc["id"]] = sc["set_id"]
                for sh in sc.get("shots", []) if isinstance(sc.get("shots"), list) else []:
                    shot_specs.append(sh)
        if not shot_specs and isinstance(storyboard.get("shots"), list):
            shot_specs = storyboard["shots"]

    if not shot_specs:
        shot_specs = [{"id": sid} for sid in sorted(set(state.keys()) | set(registry.keys()) | set(current.keys()))]

    ver_re = re.compile(r"^(?P<id>.+)-ver(?P<n>\d+)\.mp4$")

    out = []
    for spec in shot_specs:
        sid = spec.get("id") or spec.get("shot_id")
        if not sid:
            continue
        entry = state.get(sid) or {}
        attempts_list = entry.get("attempts") or []
        winner = entry.get("winner_version")
        row = current.get(sid)
        method = (row.get("method") if row else None) or ("local" if sid in registry and sid not in state else "video")

        versions = []
        seen_versions: set[int] = set()

        if method != "video":
            reg_items = registry.get(sid, []) or []
            if row:
                winner = row.get("version") if row.get("status") == "ACCEPT" else None
            else:
                last_acc = next(
                    (x for x in reversed(reg_items) if (x.get("review") or {}).get("verdict") == "ACCEPT"),
                    None,
                )
                winner = last_acc.get("version") if last_acc else None
            for x in reg_items:
                clip_url = _rel_if_exists(x.get("path"), ep_dir, proj_dir)
                if not clip_url and x.get("path"):
                    clip_url = _rel(Path(x["path"]), ep_dir)
                versions.append({
                    "version": x.get("version"),
                    "clip_url": clip_url,
                    "thumb_url": None,
                    "prompt": None,
                    "sent_prompt": None,
                    "review": x.get("review"),
                    "status": (x.get("review") or {}).get("verdict") or (row.get("status") if row else None),
                    "provider": x.get("method") or method,
                    "task_id": None,
                    "error": None,
                })
        else:
            if row:
                winner = row.get("version") if row.get("status") == "ACCEPT" else winner
            if clips_dir.exists():
                for clip in sorted(clips_dir.glob(f"{sid}-ver*.mp4")):
                    m = ver_re.match(clip.name)
                    if not m:
                        continue
                    n = int(m.group("n"))
                    seen_versions.add(n)
                    attempt = next(
                        (a for a in attempts_list if a.get("version") == n),
                        {},
                    )
                    review = attempt.get("review")
                    if not review:
                        review = _load_json(reviews_dir / f"{sid}-ver{n}.json")
                    thumb = frames_dir / f"{sid}-ver{n}_last.png"
                    recorded_prompt = attempt.get("prompt")
                    sent_prompt = sent_by_shot_ver.get(f"{sid}::{n}")
                    versions.append({
                        "version": n,
                        "clip_url": _rel(clip, ep_dir),
                        "thumb_url": _rel(thumb, ep_dir) if thumb.exists() else None,
                        "prompt": recorded_prompt,
                        "sent_prompt": sent_prompt,
                        "review": review,
                        "status": attempt.get("status"),
                        "provider": attempt.get("provider") or attempt.get("model"),
                        "task_id": attempt.get("task_id"),
                        "error": attempt.get("error"),
                    })

            # Include recorded attempts that did not produce an mp4 (e.g. FAILED)
            for idx, attempt in enumerate(attempts_list, 1):
                if not isinstance(attempt, dict):
                    continue
                n = attempt.get("version") or attempt.get("target_version")
                if n is not None and int(n) in seen_versions:
                    continue
                if n is None and attempt.get("status") != "FAILED":
                    continue
                ver_num = int(n) if n is not None else idx
                seen_versions.add(ver_num)
                versions.append({
                    "version": ver_num,
                    "clip_url": None,
                    "thumb_url": None,
                    "prompt": attempt.get("prompt"),
                    "sent_prompt": sent_by_shot_ver.get(f"{sid}::{ver_num}"),
                    "review": attempt.get("review"),
                    "status": attempt.get("status") or "FAILED",
                    "provider": attempt.get("provider") or attempt.get("model"),
                    "task_id": attempt.get("task_id"),
                    "error": attempt.get("error"),
                })
            versions.sort(key=lambda v: (v.get("version") or 0))

        win_ver = next((v for v in versions if winner is not None and v.get("version") == winner), None)
        fallback_ver = win_ver or (versions[-1] if versions else None)
        fallback_status = None
        if fallback_ver is not None:
            fallback_status = (fallback_ver.get("review") or {}).get("verdict") or (
                "ACCEPT" if win_ver and win_ver.get("clip_url") else fallback_ver.get("status")
            )
        eff_set_id = spec.get("set_id") or scene_set_map.get(spec.get("scene") or "")
        out.append({
            "id": sid,
            "method": method,
            "status": (row.get("status") if row else None) or fallback_status,
            "rendered_by": (row.get("rendered_by") if row else None) or (fallback_ver.get("provider") if fallback_ver else None),
            "scene": spec.get("scene"),
            "role": spec.get("role"),
            "set_id": eff_set_id,
            "props": spec.get("props") or [],
            "narrative_purpose": spec.get("narrative_purpose"),
            "duration": spec.get("duration"),
            "kind": (row.get("kind") if row else None) or spec.get("kind"),
            "characters": spec.get("characters", []),
            "prompt": spec.get("prompt"),
            "narration_text": spec.get("narration_text"),
            "animatic_url": animatic_by_shot.get(sid),
            "winner_version": winner,
            "versions": versions,
        })
    return out


# ---------- model call & event collectors -----------------------------------


def _extract_sent_prompt(rec: dict) -> str | None:
    """Recover the literal prompt that hit the model from one log record."""
    req = rec.get("request")
    if isinstance(req, dict):
        inp = req.get("input")
        if isinstance(inp, dict) and isinstance(inp.get("prompt"), str):
            return inp["prompt"]
        params = req.get("parameters")
        if isinstance(params, dict) and isinstance(params.get("prompt"), str):
            return params["prompt"]
        if isinstance(req.get("prompt"), str):
            return req["prompt"]
    cmd = rec.get("cmd")
    if isinstance(cmd, list):
        for i, tok in enumerate(cmd):
            if tok == "--prompt" and i + 1 < len(cmd):
                return cmd[i + 1]
    return None


_BL_GLOBAL_VALUE_FLAGS = {
    "--output", "--timeout", "--config", "--biz-from",
    "--api-key", "--base-url",
}
_BL_GLOBAL_BOOL_FLAGS = {
    "--introspect", "--quiet", "--verbose", "--dry-run", "--help", "--version",
}


def _bl_subcommands(cmd: list) -> list[str]:
    if not isinstance(cmd, list) or not cmd or cmd[0] != "bl":
        return []
    subs: list[str] = []
    i = 1
    while i < len(cmd):
        tok = str(cmd[i])
        if not subs:
            if tok in _BL_GLOBAL_VALUE_FLAGS:
                i += 2
                continue
            if any(tok.startswith(f + "=") for f in _BL_GLOBAL_VALUE_FLAGS):
                i += 1
                continue
            if tok in _BL_GLOBAL_BOOL_FLAGS:
                i += 1
                continue
        if tok.startswith("-"):
            break
        subs.append(tok)
        i += 1
    return subs


def _infer_call_kind(rec: dict) -> str:
    k = rec.get("kind")
    if k:
        return str(k)
    cmd = rec.get("cmd")
    if isinstance(cmd, list) and cmd:
        if cmd[0] == "bl":
            subs = _bl_subcommands(cmd)
            if len(subs) >= 2:
                return f"bl_{subs[0]}_{subs[1]}"
            if len(subs) == 1:
                return f"bl_{subs[0]}"
        elif cmd[0] == "openai" and len(cmd) >= 3 and cmd[1] == "images":
            return f"openai_image_{cmd[2]}"
    return "?"


def _is_video_render_record(rec: dict) -> bool:
    k = (rec.get("kind") or "").lower()
    if k in {"video_submit", "video_render", "video"}:
        return True
    subs = _bl_subcommands(rec.get("cmd"))
    if len(subs) >= 2 and subs[0] == "video":
        return subs[1] in {"generate", "ref", "edit"}
    return False


def _collect_calls(ep_dir: Path) -> dict:
    """Group model_calls.jsonl by shot; return summary + raw + sent-prompt index."""
    log = ep_dir / "logs" / "model_calls.jsonl"
    by_shot: dict = {}
    raw: list = []
    sent_by_shot_ver: dict[str, str] = {}
    total = 0
    if not log.exists():
        return {
            "by_shot": by_shot, "total": 0, "raw_count": 0,
            "raw": [], "sent_by_shot_ver": sent_by_shot_ver,
        }
    for line in log.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        total += 1
        raw.append(rec)
        sid = rec.get("shot_id") or rec.get("shot") or "_project_"
        slot = by_shot.setdefault(sid, {"count": 0, "duration_ms": 0.0, "kinds": {}})
        slot["count"] += 1
        d = rec.get("duration_ms") or 0
        try:
            slot["duration_ms"] += float(d)
        except (TypeError, ValueError):
            pass
        k = _infer_call_kind(rec)
        slot["kinds"][k] = slot["kinds"].get(k, 0) + 1

        if _is_video_render_record(rec):
            prompt = _extract_sent_prompt(rec)
            if prompt:
                ver = rec.get("version") or rec.get("attempt")
                if ver is not None:
                    key = f"{sid}::{ver}"
                    sent_by_shot_ver.setdefault(key, prompt)
    return {
        "by_shot": by_shot, "total": total, "raw_count": len(raw),
        "raw": raw, "sent_by_shot_ver": sent_by_shot_ver,
    }


def _collect_events(ep_dir: Path, db_data: dict) -> list[dict]:
    events = db_data.get("events") or []
    if events:
        return events
    report = _load_json(ep_dir / "production_report.json") or {}
    rep_events = report.get("events")
    return rep_events if isinstance(rep_events, list) else []


# ---------- master & 3.0 delivery collectors --------------------------------


def _collect_final(ep_dir: Path, project: str, episode_norm: str) -> tuple[dict | None, list[dict]]:
    """Collect stitched master(s) under episode/final/ using deterministic 3.0 naming."""
    final_dir = ep_dir / "final"
    if not final_dir.exists():
        return None, []
    cands = sorted(final_dir.glob("*.mp4"), key=lambda p: p.name)
    if not cands:
        return None, []
    ep_num = episode_norm.removeprefix("episode-")
    preferred_names = [
        "viral-master.mp4",
        f"{project}-{ep_num}.mp4",
        f"{project}-{episode_norm}.mp4",
    ]
    chosen = None
    for name in preferred_names:
        hit = next((c for c in cands if c.name == name), None)
        if hit is not None:
            chosen = hit
            break
    if chosen is None:
        chosen = max(cands, key=lambda p: p.stat().st_mtime)

    def _pack(p: Path) -> dict:
        return {
            "name": p.name,
            "url": _rel(p, ep_dir),
            "size_bytes": p.stat().st_size,
        }

    return _pack(chosen), [_pack(c) for c in cands]


def _inspect_delivery_dir(d: Path, ep_dir: Path, proj_dir: Path, authoritative: bool = False) -> dict | None:
    final_mp4 = d / "final.mp4"
    clean_mp4 = d / "final_clean.mp4"
    if not final_mp4.is_file() and not clean_mp4.is_file():
        return None

    def _file_info(p: Path) -> dict | None:
        if not p.is_file():
            return None
        return {
            "name": p.name,
            "url": _rel(p, ep_dir),
            "size_bytes": p.stat().st_size,
        }

    cover = None
    for cname in ("cover.png", "cover.jpg", "cover.jpeg", "cover.webp"):
        cp = d / cname
        if cp.is_file():
            cover = _rel(cp, ep_dir)
            break

    previews = []
    for sub in (d / "preview", d):
        if sub.is_dir():
            for f in _sorted_dir(sub):
                if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                    if sub == d and not any(k in f.name.lower() for k in ("subtitle", "compare", "preview")):
                        continue
                    url = _rel(f, ep_dir)
                    if url not in [x["url"] for x in previews]:
                        previews.append({"name": f.name, "url": url})

    copy_text = None
    copy_name = None
    for cname in ("publish_copy.md", "publishing_copy.md", "social_copy.md", "copywriting.md", "copy.md"):
        txt = _read_text(d / cname)
        if txt and txt.strip():
            copy_text = txt
            copy_name = cname
            break

    qa_text = None
    qa_name = None
    for qname in ("quality_report.md", "qa_report.md", "qc_report.md", "acceptance_report.md", "verification_report.md"):
        txt = _read_text(d / qname)
        if txt and txt.strip():
            qa_text = txt
            qa_name = qname
            break

    srt_text = _read_text(d / "speech.srt")
    timeline = _load_json(d / "timeline.json")
    render_report = _load_json(d / "render_report.json")
    resolved_style = _load_json(d / "resolved_style.json")
    cues = _load_json(d / "y2k_cues.json")

    mtime = max(
        p.stat().st_mtime for p in (final_mp4, clean_mp4) if p.is_file()
    )
    return {
        "name": d.name,
        "source": _path_source(d, proj_dir),
        "authoritative": authoritative,
        "mtime": mtime,
        "final": _file_info(final_mp4),
        "final_clean": _file_info(clean_mp4),
        "cover_url": cover,
        "render_report": render_report if isinstance(render_report, dict) else None,
        "resolved_style": resolved_style if isinstance(resolved_style, dict) else None,
        "timeline_segments": len(timeline.get("segments") or []) if isinstance(timeline, dict) else None,
        "timeline_url": _rel(d / "timeline.json", ep_dir) if (d / "timeline.json").is_file() else None,
        "srt": srt_text,
        "has_ass": (d / "speech.ass").is_file(),
        "cues_count": len(cues) if isinstance(cues, list) else (len(cues.get("cues") or []) if isinstance(cues, dict) else None),
        "previews": previews[:12],
        "publish_copy": copy_text,
        "publish_copy_name": copy_name,
        "qa_report": qa_text,
        "qa_report_name": qa_name,
    }


def _collect_deliveries(proj_dir: Path, ep_dir: Path, db_data: dict) -> list[dict]:
    """Find 3.0 delivery folders (receipt-authoritative first, then project/episode scans)."""
    seen: set[Path] = set()
    deliveries: list[dict] = []

    rcpt = (db_data.get("receipts") or {}).get("delivery") or {}
    for raw_f in rcpt.get("files") or []:
        p = _resolve_local_file(raw_f, ep_dir, proj_dir)
        if p and p.name in ("final.mp4", "final_clean.mp4"):
            d = p.parent.resolve()
            if d not in seen:
                seen.add(d)
                info = _inspect_delivery_dir(d, ep_dir, proj_dir, authoritative=True)
                if info:
                    deliveries.append(info)

    search_roots = [proj_dir, ep_dir]
    if proj_dir.parent.name == "projects":
        search_roots.append(proj_dir.parent.parent)

    cand_dirs: list[Path] = []
    for root in search_roots:
        if not root.is_dir():
            continue
        for child in _sorted_dir(root):
            if not child.is_dir() or child.name.startswith("."):
                continue
            if child.name in ("cast", "movie-set", "props", "bgm", "clips", "frames", "scenes", "logs", "projects"):
                continue
            if (child / "final.mp4").is_file() or (child / "final_clean.mp4").is_file():
                cand_dirs.append(child.resolve())

    extra = []
    for d in cand_dirs:
        if d in seen:
            continue
        seen.add(d)
        info = _inspect_delivery_dir(d, ep_dir, proj_dir, authoritative=False)
        if info:
            extra.append(info)

    extra.sort(key=lambda x: (x["mtime"], x["name"]), reverse=True)
    deliveries.extend(extra)
    return deliveries


def _collect_bgm(proj_dir: Path, ep_dir: Path) -> list[dict]:
    out = []
    seen_urls: set[str] = set()
    for source_label, bgm_dir in (("episode bgm/", ep_dir / "bgm"), ("bgm/", proj_dir / "bgm")):
        if bgm_dir.exists():
            for f in _sorted_dir(bgm_dir):
                if f.is_file() and f.suffix.lower() in AUDIO_EXTS:
                    u = _rel(f, ep_dir)
                    if u not in seen_urls:
                        seen_urls.add(u)
                        out.append({"name": f.name, "url": u, "source": source_label})

    audio_plan = {}
    for _ap_name in ("audio_plan.json", "voice_plan.json", "mix_plan.json"):
        _part = _load_json(ep_dir / _ap_name)
        if isinstance(_part, dict):
            if _ap_name == "voice_plan.json" and "voices" not in _part:
                audio_plan.setdefault("voices", {}).update(_part)
            else:
                if isinstance(_part.get("voices"), dict):
                    audio_plan.setdefault("voices", {}).update(_part["voices"])
                for _k, _v in _part.items():
                    if _k != "voices":
                        audio_plan[_k] = _v
    audio_plan = audio_plan or None
    if isinstance(audio_plan, dict):
        refs: list[tuple[str, str]] = []
        if isinstance(audio_plan.get("bgm"), str):
            refs.append(("audio_plan.bgm", audio_plan["bgm"]))
        if isinstance(audio_plan.get("scene_tracks"), dict):
            for sid, path in audio_plan["scene_tracks"].items():
                if isinstance(path, str):
                    refs.append((f"scene_track:{sid}", path))
        for tag, raw in refs:
            p = _resolve_local_file(raw, ep_dir, proj_dir)
            if p and p.is_file():
                u = _rel(p, ep_dir)
                if u not in seen_urls:
                    seen_urls.add(u)
                    out.append({"name": p.name, "url": u, "source": tag})
    return out


# ---------- HTML emission ---------------------------------------------------


_MARKED_JS = (_HERE / "vendor" / "marked.min.js").read_text(encoding="utf-8")


def _html(payload: dict) -> str:
    data_json = (
        json.dumps(payload, ensure_ascii=False, default=str)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    title = html.escape(f"{payload['project']} · {payload['episode']} · viewer")
    marked_js = _MARKED_JS.replace("</script>", "<\\/script>")
    plan = payload.get("plan") or {}
    mode_label = plan.get("primary") or "—"
    style_label = plan.get("style_id") or "—"
    pipe = payload.get("pipeline") or {}
    pipe_meta = f"{pipe.get('done_count', 0)}/{pipe.get('total_count', 0)}" if pipe.get("total_count") else "—"

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{title}</title>
<script>{marked_js}</script>
<style>
:root {{
  --bg:#0e1116; --panel:#161b22; --panel2:#1e242d; --border:#2a313c;
  --fg:#e6edf3; --mute:#8b949e; --accent:#58a6ff; --gold:#f0b429;
  --good:#3fb950; --bad:#f85149; --warn:#d29922; --purple:#a371f7;
  --code:#1f262f;
}}
* {{ box-sizing: border-box; }}
html, body {{ margin:0; padding:0; background:var(--bg); color:var(--fg);
  font: 14px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
        "Microsoft YaHei", Helvetica, Arial, sans-serif; }}
a {{ color: var(--accent); }}
.layout {{ display: grid; grid-template-columns: 232px 1fr; min-height: 100vh; }}
nav {{ position: sticky; top:0; height:100vh; overflow:auto; padding:18px 14px;
  background:var(--panel); border-right:1px solid var(--border); }}
nav h1 {{ font-size:12.5px; color:var(--mute); margin:0 0 10px; font-weight:600; letter-spacing:.5px; text-transform:uppercase; }}
nav .meta {{ font-size:12px; color:var(--mute); margin-bottom:14px; line-height:1.7; }}
nav .meta b {{ color: var(--fg); }}
nav ul {{ list-style:none; padding:0; margin:0; }}
nav li a {{ display:block; padding:6px 10px; border-radius:6px; color:var(--fg);
  text-decoration:none; font-size:13px; }}
nav li a:hover {{ background:var(--panel2); }}
main {{ padding:28px 40px; max-width: 1240px; min-width: 0; }}
section {{ margin-bottom: 44px; scroll-margin-top: 20px; }}
section h2 {{ font-size:20px; margin:0 0 16px; padding-bottom:8px; border-bottom:1px solid var(--border); }}
section h3 {{ font-size:15px; margin:20px 0 8px; color:var(--mute); }}
.card {{ background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:16px; margin-bottom:14px; }}
.md {{ background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:16px 20px; overflow-wrap:anywhere; }}
.md h1,.md h2,.md h3 {{ color:var(--fg); border:none; margin-top:18px; }}
.md p {{ margin: .6em 0; }}
.md code {{ background:var(--code); padding:1px 4px; border-radius:3px; font-size:12.5px; }}
.md pre {{ background:var(--code); padding:12px; border-radius:6px; overflow:auto; white-space: pre-wrap; word-break: break-word; }}
.md blockquote {{ border-left:3px solid var(--accent); margin:0; padding:.2em 1em; color:var(--mute); }}
details {{ background:var(--panel); border:1px solid var(--border); border-radius:6px; padding:8px 12px; margin: 6px 0; }}
details > summary {{ cursor:pointer; color:var(--mute); font-size:13px; user-select:none; }}
details[open] > summary {{ color: var(--fg); margin-bottom: 8px; }}
.grid {{ display:grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap:14px; }}
.kv-grid {{ display:grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap:10px; }}
.kv {{ background:var(--panel2); border:1px solid var(--border); border-radius:6px; padding:8px 10px; }}
.kv .k {{ font-size:11px; color:var(--mute); text-transform:uppercase; letter-spacing:.3px; }}
.kv .v {{ font-size:13.5px; color:var(--fg); font-weight:500; margin-top:2px; overflow-wrap:anywhere; }}
.stage-bar {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:10px; }}
.stage-chip {{ display:inline-flex; align-items:center; gap:6px; padding:4px 10px; border-radius:6px;
  font-size:12px; background:var(--panel2); border:1px solid var(--border); }}
.stage-chip.DONE {{ border-color:var(--good); color:#a6f4b4; }}
.stage-chip.PENDING {{ border-color:var(--warn); color:#f6d365; }}
.stage-chip.REWORK, .stage-chip.ESCALATED, .stage-chip.ERROR {{ border-color:var(--bad); color:#ffa198; }}
.stage-chip.NOT_STARTED {{ color:var(--mute); }}
.scope-block {{ margin-bottom: 20px; }}
.scope-head {{ display:flex; align-items:center; flex-wrap:wrap; gap:8px; margin: 8px 0 10px; }}
.scope-head h3 {{ margin:0; font-size:15px; color:var(--fg); }}
.scope-badge {{ display:inline-block; font-size:11px; padding:2px 8px; border-radius:4px;
  background:var(--panel2); color:var(--mute); }}
.scope-badge.episode {{ background:#123a52; color:#9bd7ff; }}
.scope-badge.global {{ background:#3b2f16; color:#ffd479; }}
.source-line {{ font-size:11px; color:var(--mute); margin: -4px 0 10px; }}
.source-line code {{ background:var(--code); padding:1px 4px; border-radius:3px; }}
.entity {{ background:var(--panel); border:1px solid var(--border); border-radius:8px; padding:12px; }}
.entity img {{ width:100%; height:180px; object-fit:contain; border-radius:6px; background:var(--bg); }}
.entity video {{ width:100%; max-height:180px; border-radius:6px; background:#000; margin-top:6px; }}
.entity h4 {{ margin: 10px 0 6px; font-size: 15px; }}
.entity audio {{ width:100%; margin-top:6px; }}
.entity .fm {{ font-size:12px; color:var(--mute); line-height:1.5; }}
.entity .fm span {{ display:inline-block; margin:0 8px 3px 0; }}
.shot {{ background:var(--panel); border:1px solid var(--border); border-radius:10px; padding:16px; margin-bottom:18px; }}
.shot-head {{ display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-bottom:10px; }}
.shot-head .id {{ font-weight:600; font-size:15px; }}
.shot-head .pill {{ background:var(--panel2); color:var(--mute); font-size:11px; padding:2px 8px; border-radius: 20px; }}
.shot-head .pill.method {{ background:#182b3a; color:#79c0ff; }}
.shot-head .purpose {{ color:var(--mute); font-size:13px; flex-basis:100%; margin-top:2px; }}
.tabs {{ display:flex; gap:6px; margin: 10px 0 12px; flex-wrap:wrap; }}
.tab {{ background:var(--panel2); color:var(--fg); border:1px solid var(--border);
  padding:5px 12px; border-radius: 6px; cursor:pointer; font-size:13px; }}
.tab.active {{ background:var(--accent); color:#fff; border-color:transparent; }}
.tab.winner::after {{ content: " ★"; color: var(--gold); }}
.tab.active.winner::after {{ color: #fff; }}
.tab.failed {{ border-color:var(--bad); color:#ffa198; }}
.version-body {{ display: grid; grid-template-columns: minmax(280px, 1.35fr) minmax(240px, 1fr); gap: 16px; align-items: start; }}
@media (max-width: 900px) {{
  .layout {{ grid-template-columns: 1fr; }}
  nav {{ position: static; height: auto; border-right: none; border-bottom: 1px solid var(--border); }}
  main {{ padding: 20px; }}
  .version-body {{ grid-template-columns: 1fr; }}
}}
.version-body video {{ width:100%; max-height: 440px; background:#000; border-radius:6px; }}
.review {{ font-size: 13px; }}
.review .score {{ font-size: 22px; font-weight: 600; }}
.verdict {{ display:inline-block; padding:1px 8px; border-radius:4px; font-size:11px; font-weight:600;
  vertical-align: middle; background:var(--panel2); color:var(--fg); }}
.review .verdict {{ margin-left:8px; }}
.verdict.ACCEPT, .verdict.DONE, .verdict.PASS {{ background:var(--good); color:#fff; }}
.verdict.REJECT, .verdict.FAILED, .verdict.ESCALATED {{ background:var(--bad); color:#fff; }}
.verdict.PENDING, .verdict.RETRY_REVIEW, .verdict.UNRESOLVED, .verdict.STALE, .verdict.REWORK {{ background:var(--warn); color:#111; }}
.verdict.ERROR {{ background:var(--purple); color:#fff; }}
.verdict.UNKNOWN, .verdict.NEW, .verdict.MISSING, .verdict.UNTRACKED {{ background:var(--mute); color:#111; }}
.review table {{ width:100%; border-collapse:collapse; margin: 8px 0; }}
.review td {{ padding: 3px 6px; border-bottom: 1px solid var(--border); font-size: 12.5px; }}
.review td:last-child {{ text-align:right; color:var(--accent); font-variant-numeric: tabular-nums; }}
.review .critique {{ color: var(--mute); white-space: pre-wrap; font-size: 12.5px; margin-top: 8px; }}
.thumb {{ width:100%; max-height: 300px; object-fit:contain; border-radius:4px; margin-top:8px; background:var(--bg); }}
.table-wrap {{ overflow-x:auto; }}
.data-table {{ width:100%; border-collapse:collapse; }}
.data-table th, .data-table td {{ padding:6px 10px; border-bottom:1px solid var(--border); text-align:left; font-size:13px; vertical-align:top; }}
.data-table th {{ color: var(--mute); font-weight:500; }}
.data-table tr.row:hover {{ background: var(--panel2); cursor:pointer; }}
.modal {{ position:fixed; inset:0; background:rgba(0,0,0,.7); display:none; align-items:center; justify-content:center; z-index: 99; }}
.modal.open {{ display:flex; }}
.modal .box {{ background:var(--panel); border:1px solid var(--border); border-radius:8px;
  max-width: 82vw; max-height: 82vh; overflow: auto; padding: 20px; }}
.modal pre {{ font-size:12px; background:var(--code); padding:12px; border-radius:6px; white-space:pre-wrap; word-break:break-word; }}
.dual-video {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap:16px; }}
.final video {{ width:100%; max-height: 62vh; background:#000; border-radius:6px; }}
.cover-img {{ max-width:260px; max-height:360px; object-fit:contain; border-radius:8px; border:1px solid var(--border); background:var(--bg); }}
.empty {{ color: var(--mute); font-style: italic; }}
.kpill {{ display:inline-block; background:var(--panel2); color:var(--mute); font-size:11px; padding:1px 8px; border-radius: 4px; }}
.kpill.real {{ background:#123a29; color:#7ee787; }}
.kpill.ai {{ background:#1c2d4a; color:#79c0ff; }}
.kpill.fallback {{ background:#4a2f0c; color:#f0b429; }}
.error-box {{ background:#2d1215; border:1px solid var(--bad); border-radius:6px; padding:10px 12px; color:#ffa198; font-size:13px; }}
</style>
</head>
<body>
<div class="layout">
<nav>
  <h1>viral-video {html.escape(VERSION)}</h1>
  <div class="meta">
    <div>project · <b>{html.escape(payload['project'])}</b></div>
    <div>episode · <b>{html.escape(payload['episode'])}</b></div>
    <div>mode · <b>{html.escape(str(mode_label))}</b> · <b>{html.escape(str(style_label))}</b></div>
    <div>shots · <b>{len(payload['shots'])}</b> · stages · <b>{html.escape(pipe_meta)}</b></div>
  </div>
  <ul>
    <li><a href="#final">Final &amp; Delivery</a></li>
    <li><a href="#overview">Plan &amp; Pipeline</a></li>
    <li><a href="#premise">Premise</a></li>
    <li><a href="#lore">Lore</a></li>
    <li><a href="#direction">Direction</a></li>
    <li><a href="#media-sources">Media Sources</a></li>
    <li><a href="#script">Script</a></li>
    <li><a href="#scenes">Scenes</a></li>
    <li><a href="#cast">Cast</a></li>
    <li><a href="#sets">Movie sets</a></li>
    <li><a href="#props">Props</a></li>
    <li><a href="#animatic">Animatic</a></li>
    <li><a href="#bgm">BGM &amp; Audio</a></li>
    <li><a href="#shots">Shots</a></li>
    <li><a href="#calls">Calls &amp; Events</a></li>
  </ul>
</nav>
<main>
  <section id="final"><h2>Final &amp; Delivery</h2><div id="x-final" class="final"></div></section>
  <section id="models" hidden><h2>最近一批预估与选模依据</h2><div id="model-list"></div></section>
  <section id="sync" hidden><h2>音画同步与角色声音复核</h2><div id="sync-data"></div></section>
  <section id="overview"><h2>Creative Plan &amp; Production Pipeline</h2><div id="x-overview"></div></section>
  <section id="premise"><h2>Premise (initial prompt)</h2><div id="x-premise"></div></section>
  <section id="lore"><h2>Lore (story bible)</h2><div id="x-lore"></div></section>
  <section id="direction"><h2>Direction</h2><div id="x-direction"></div></section>
  <section id="media-sources"><h2>Media Sources &amp; Sourcing Decisions</h2><div id="x-media-sources"></div></section>
  <section id="script"><h2>Script</h2><div id="x-script"></div></section>
  <section id="scenes"><h2>Scenes</h2><div id="x-scenes"></div></section>
  <section id="cast"><h2>Cast</h2><div id="x-cast"></div></section>
  <section id="sets"><h2>Movie sets</h2><div id="x-sets"></div></section>
  <section id="props"><h2>Props</h2><div id="x-props"></div></section>
  <section id="animatic"><h2>Animatic (Static Storyboard)</h2><div id="x-animatic"></div></section>
  <section id="bgm"><h2>BGM &amp; Audio</h2><div id="x-bgm"></div></section>
  <section id="shots"><h2>Shots</h2><div id="x-shots"></div></section>
  <section id="calls"><h2>Model Calls &amp; Ledger Events</h2><div id="x-calls" class="calls"></div></section>
</main>
</div>

<div id="modal" class="modal"><div class="box"><pre id="modal-body"></pre></div></div>

<script type="application/json" id="data">{data_json}</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
for (const shot of (D.execution?.shots || [])) {{
  if (!shot.decision) continue;
  document.getElementById('models').hidden = false;
  const details = document.createElement('details');
  const title = document.createElement('summary');
  title.textContent = [shot.id, shot.model_id, shot.decision.transport, shot.decision.evidence_scope].join(' · ');
  const text = document.createElement('pre');
  text.textContent = JSON.stringify(shot.decision, null, 2);
  details.append(title, text);
  document.getElementById('model-list').append(details);
}}
for (const [name, report] of Object.entries(D.sync_reports || {{}})) {{
  document.getElementById('sync').hidden = false;
  const details = document.createElement('details');
  const title = document.createElement('summary');
  title.textContent = name + ' · ' + (report?.verdict || '技术记录，另见 Agent 评估');
  const text = document.createElement('pre');
  text.textContent = JSON.stringify(report, null, 2);
  details.append(title);
  if (/^[a-zA-Z0-9_-]+[.]json$/.test(name)) {{
    const player = document.createElement('video');
    player.controls = true;
    player.preload = 'none';
    player.style.maxWidth = '360px';
    player.src = 'sync_reports/' + name.slice(0, -5) + '.mp4';
    details.append(player);
  }}
  details.append(text);
  document.getElementById('sync-data').append(details);
}}
const $ = (id) => document.getElementById(id);
const esc = (s) => (s == null ? '' : String(s).replace(/[&<>"']/g, c => (
  {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c])));
const safeHref = (u) => {{
  if (!u || typeof u !== 'string') return '';
  const t = u.trim();
  if (/^https?:\\/\\//i.test(t) || (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(t))) return esc(t);
  return '';
}};
const md = (txt) => {{
  if (!txt) return '<div class="empty">(empty)</div>';
  try {{ return marked.parse(txt); }} catch (e) {{ return '<pre>' + esc(txt) + '</pre>'; }}
}};
const missing = (msg) => `<div class="empty">${{esc(msg || '(missing)')}}</div>`;
const fmtMB = (b) => b == null ? '' : `${{(b/1024/1024).toFixed(1)}} MB`;
const fmtVal = (v) => {{
  if (v == null) return '';
  if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') return esc(String(v));
  if (Array.isArray(v)) {{
    if (!v.length) return '<span class="empty">[]</span>';
    if (v.every(x => typeof x !== 'object' || x === null)) return v.map(x => `<span class="kpill">${{esc(x)}}</span>`).join(' ');
    return `<pre style="margin:4px 0;font-size:12px">${{esc(JSON.stringify(v, null, 2))}}</pre>`;
  }}
  return `<pre style="margin:4px 0;font-size:12px">${{esc(JSON.stringify(v, null, 2))}}</pre>`;
}};

// ---- modal helper
const openModal = (obj) => {{
  $('modal-body').textContent = typeof obj === 'string' ? obj : JSON.stringify(obj, null, 2);
  $('modal').classList.add('open');
}};
$('modal').addEventListener('click', (e) => {{ if (e.target.id === 'modal') $('modal').classList.remove('open'); }});

// ---- final & delivery
(() => {{
  const parts = [];
  const dels = D.deliveries || [];
  if (dels.length) {{
    const renderDel = (del, openByDefault) => {{
      const rr = del.render_report || {{}};
      const rs = del.resolved_style || {{}};
      const badges = [
        del.authoritative ? `<span class="verdict ACCEPT">delivery receipt</span>` : '',
        rr.renderer ? `<span class="kpill">renderer: ${{esc(rr.renderer)}}</span>` : '',
        rs.id ? `<span class="kpill">style: ${{esc(rs.id)}}</span>` : '',
        del.timeline_segments != null ? `<span class="kpill">timeline: ${{del.timeline_segments}} segs</span>` : '',
        del.srt ? `<span class="kpill">SRT</span>` : '',
        del.has_ass ? `<span class="kpill">ASS</span>` : '',
        del.cues_count != null ? `<span class="kpill">cues: ${{del.cues_count}}</span>` : '',
      ].filter(Boolean).join(' ');

      const videos = [];
      if (del.final) {{
        videos.push(`<div>
          <div style="margin-bottom:6px"><b>发行版 · ${{esc(del.final.name)}}</b> · ${{fmtMB(del.final.size_bytes)}}</div>
          <video controls preload="metadata" src="${{esc(del.final.url)}}"></video>
        </div>`);
      }}
      if (del.final_clean) {{
        videos.push(`<div>
          <div style="margin-bottom:6px"><b>干净母版 · ${{esc(del.final_clean.name)}}</b> · ${{fmtMB(del.final_clean.size_bytes)}}</div>
          <video controls preload="metadata" src="${{esc(del.final_clean.url)}}"></video>
        </div>`);
      }}

      const extras = [];
      if (del.cover_url) {{
        extras.push(`<details><summary>Cover</summary><img class="cover-img" src="${{esc(del.cover_url)}}" alt="cover"></details>`);
      }}
      if (del.previews && del.previews.length) {{
        extras.push(`<details><summary>Subtitle / Visual Previews (${{del.previews.length}})</summary>
          <div class="grid">${{del.previews.map(p => `<div class="entity"><img src="${{esc(p.url)}}" alt="${{esc(p.name)}}"><div style="font-size:11px;color:var(--mute);margin-top:4px">${{esc(p.name)}}</div></div>`).join('')}}</div>
        </details>`);
      }}
      if (del.publish_copy) {{
        extras.push(`<details><summary>Publish Copy (${{esc(del.publish_copy_name)}})</summary><div class="md">${{md(del.publish_copy)}}</div></details>`);
      }}
      if (del.qa_report) {{
        extras.push(`<details><summary>QA / Acceptance Report (${{esc(del.qa_report_name)}})</summary><div class="md">${{md(del.qa_report)}}</div></details>`);
      }}
      if (del.srt) {{
        extras.push(`<details><summary>speech.srt</summary><div class="md"><pre>${{esc(del.srt)}}</pre></div></details>`);
      }}

      const body = `
        <div class="source-line" style="margin-top:0">delivery · <code>${{esc(del.source)}}</code> ${{badges}}</div>
        <div class="dual-video">${{videos.join('')}}</div>
        ${{extras.join('')}}
      `;
      return openByDefault
        ? `<div class="card">${{body}}</div>`
        : `<details><summary>Other delivery · ${{esc(del.name)}} (${{esc(del.source)}})</summary><div style="margin-top:10px">${{body}}</div></details>`;
    }};
    parts.push(renderDel(dels[0], true));
    for (let i = 1; i < dels.length; i++) parts.push(renderDel(dels[i], false));
  }}

  if (D.final) {{
    const cands = D.final_candidates || [D.final];
    const masterHtml = `
      <div style="margin-bottom:8px"><b>Stitched Master · ${{esc(D.final.name)}}</b> · ${{fmtMB(D.final.size_bytes)}}</div>
      <video controls preload="metadata" src="${{esc(D.final.url)}}"></video>
      ${{cands.length > 1 ? `<details style="margin-top:8px"><summary>All files in episode/final/ (${{cands.length}})</summary>
        ${{cands.map(c => `<div style="margin:8px 0"><b>${{esc(c.name)}}</b> · ${{fmtMB(c.size_bytes)}}<br><video controls preload="metadata" src="${{esc(c.url)}}" style="max-height:300px"></video></div>`).join('')}}
      </details>` : ''}}
    `;
    parts.push(dels.length
      ? `<details><summary>Stitched master in episode/final/ (${{esc(D.final.name)}})</summary><div style="margin-top:10px">${{masterHtml}}</div></details>`
      : `<div class="card">${{masterHtml}}</div>`);
  }}
  $('x-final').innerHTML = parts.length ? parts.join('') : missing('(not stitched or delivered yet)');
}})();

// ---- creative plan & 3.0 pipeline
(() => {{
  const blocks = [];
  const p = D.plan;
  if (p) {{
    const kv = [
      ['Primary Mode', p.primary],
      ['Secondary', (p.secondary || []).join(', ') || '—'],
      ['Style ID', p.style_id],
      ['Style Brief', p.style_brief],
      ['Spec', `${{p.ratio || '9:16'}} · ${{p.resolution || '720P'}} · ${{p.duration ? p.duration + 's' : '—'}}`],
      ['Production Mode', p.production_mode],
      ['Audio / Subs', `dialogue=${{p.dialogue}} · narration=${{p.narration}} · subtitles=${{p.subtitles}}`],
      ['Subtitle Renderer', (p.subtitle_options && p.subtitle_options.renderer) || 'auto'],
      p.max_ai_seconds != null ? ['Max AI Seconds', `${{p.max_ai_seconds}}s`] : null,
      p.allow_empty_assets ? ['Empty Assets Exempt', p.allow_empty_assets_reason || 'true'] : null,
    ].filter(Boolean);
    blocks.push(`<div class="card">
      <h3 style="margin-top:0">Creative Plan</h3>
      <div class="kv-grid">${{kv.map(([k, v]) => `<div class="kv"><div class="k">${{esc(k)}}</div><div class="v">${{esc(v ?? '—')}}</div></div>`).join('')}}</div>
      <details style="margin-top:10px"><summary>Raw creative_plan.json</summary><div class="md"><pre>${{esc(JSON.stringify(p, null, 2))}}</pre></div></details>
    </div>`);
  }}
  const pipe = D.pipeline;
  if (pipe && pipe.stages && pipe.stages.length) {{
    const badge = pipe.accepted
      ? `<span class="verdict ACCEPT">ACCEPTED</span>`
      : `<span class="kpill">${{pipe.done_count}} / ${{pipe.total_count}} DONE</span>`;
    blocks.push(`<div class="card">
      <div style="display:flex;align-items:center;gap:10px"><h3 style="margin:0">Quality Gates</h3>${{badge}}
        ${{!pipe.db_exists ? '<span class="kpill">no production.db</span>' : ''}}
      </div>
      <div class="stage-bar">${{pipe.stages.map(s => `<div class="stage-chip ${{esc(s.status)}}" title="${{esc(s.status)}}">
        <b>${{esc(s.stage)}}</b><span>${{esc(s.status)}}</span>${{s.file_count ? `<span>(${{s.file_count}})</span>` : ''}}
      </div>`).join('')}}</div>
      ${{pipe.stages.some(s => s.decision) ? `<details style="margin-top:10px"><summary>Stage Inspection Evidence</summary>
        ${{pipe.stages.filter(s => s.decision).map(s => `<div style="margin:8px 0"><b>${{esc(s.stage)}}</b> <span class="verdict ${{esc(s.status)}}">${{esc(s.status)}}</span>${{fmtVal(s.decision)}}</div>`).join('')}}
      </details>` : ''}}
    </div>`);
  }}
  $('x-overview').innerHTML = blocks.length ? blocks.join('') : missing('(no creative_plan.json or pipeline metadata)');
}})();

// ---- markdown sections
$('x-premise').innerHTML = D.premise
  ? `<div class="md">${{md(D.premise)}}</div>` +
    (D.premise_source ? `<div style="margin-top:6px;font-size:11px;color:var(--mute)">source · <code>${{esc(D.premise_source)}}</code></div>` : '')
  : missing('(no initialPrompt.md / premise.md found in project or episode dir)');

const renderLoreSections = () => {{
  const sections = D.lore_sections || [];
  if (sections.length) {{
    return sections.map(s => `<div class="scope-block">
      <div class="scope-head">
        <h3>${{esc(s.label || s.scope || 'Lore')}}</h3>
        <span class="scope-badge ${{esc(s.scope || '')}}">${{esc(s.scope || '')}}</span>
      </div>
      ${{s.source ? `<div class="source-line">source · <code>${{esc(s.source)}}</code></div>` : ''}}
      <div class="md">${{md(s.body)}}</div>
    </div>`).join('');
  }}
  return D.lore ? `<div class="md">${{md(D.lore)}}</div>` : missing('(no lore.md found)');
}};
$('x-lore').innerHTML = renderLoreSections();
$('x-script').innerHTML = D.script ? `<div class="md">${{md(D.script)}}</div>` : missing('(no script.md found)');

// ---- direction (supports canonical 3.0 schema + graceful fallback for custom keys)
if (D.direction && typeof D.direction === 'object') {{
  const dd = D.direction;
  const av = dd.audiovisual_decisions && typeof dd.audiovisual_decisions === 'object' ? dd.audiovisual_decisions : null;
  const tones = dd.tone_dimensions && typeof dd.tone_dimensions === 'object' ? dd.tone_dimensions : null;
  const motifs = (dd.imagery_system && Array.isArray(dd.imagery_system.motifs)) ? dd.imagery_system.motifs : null;
  const handled = new Set(['tone_dimensions', 'director_reference', 'audiovisual_decisions', 'imagery_system']);
  const cards = [];

  if (tones || dd.director_reference || dd.director_tone) {{
    const toneLine = tones
      ? `${{esc(tones.primary || '')}}${{tones.secondary ? ' · ' + esc(tones.secondary) : ''}}`
      : fmtVal(dd.director_tone);
    if (dd.director_tone) handled.add('director_tone');
    cards.push(`<div class="card">
      ${{toneLine ? `<div><b>Tone:</b> ${{toneLine}}</div>` : ''}}
      ${{dd.director_reference ? `<div style="margin-top:4px"><b>Director ref:</b> ${{fmtVal(dd.director_reference)}}</div>` : ''}}
    </div>`);
  }}
  if (av && Object.keys(av).length) {{
    cards.push(`<div class="card">
      <h3 style="margin-top:0">Audiovisual Decisions</h3>
      ${{Object.entries(av).map(([k, v]) => `<div style="margin:6px 0;font-size:13px;"><b>${{esc(k)}}:</b> <span style="color:var(--mute)">${{fmtVal(v)}}</span></div>`).join('')}}
    </div>`);
  }}
  if (motifs && motifs.length) {{
    cards.push(`<div class="card"><h3 style="margin-top:0">Motifs</h3>${{motifs.map(m => `<div style="margin:6px 0"><b>${{esc(m.name)}}</b> — <span style="color:var(--mute)">${{esc(m.meaning)}}</span> ${{(m.landings || []).map(l => `<span class="kpill">${{esc(l)}}</span>`).join(' ')}}</div>`).join('')}}</div>`);
  }} else if (Array.isArray(dd.imagery_system) && dd.imagery_system.length) {{
    cards.push(`<div class="card"><h3 style="margin-top:0">Imagery System</h3><ul>${{dd.imagery_system.map(x => `<li>${{fmtVal(x)}}</li>`).join('')}}</ul></div>`);
  }}
  const extraEntries = Object.entries(dd).filter(([k]) => !handled.has(k));
  if (extraEntries.length) {{
    cards.push(`<div class="card">
      <h3 style="margin-top:0">Additional Direction Notes</h3>
      ${{extraEntries.map(([k, v]) => `<div style="margin:6px 0;font-size:13px;"><b>${{esc(k)}}:</b> <span style="color:var(--mute)">${{fmtVal(v)}}</span></div>`).join('')}}
    </div>`);
  }}
  $('x-direction').innerHTML = cards.length ? cards.join('') : `<div class="card"><pre>${{esc(JSON.stringify(dd, null, 2))}}</pre></div>`;
}} else {{ $('x-direction').innerHTML = missing('(no direction.json)'); }}

// ---- media sources (3.0 real vs AI sourcing gate)
(() => {{
  const ms = D.media_sources;
  if (!ms) {{ $('x-media-sources').innerHTML = missing('(no media_sources.json)'); return; }}
  const parts = [];
  const stratClass = (s) => {{
    if (!s) return '';
    if (s === 'ai_fallback') return 'fallback';
    if (s === 'ai_generated') return 'ai';
    return 'real';
  }};
  if (ms.real_media_not_applicable_reason) {{
    parts.push(`<div class="card"><b>Real-media exemption:</b> <span style="color:var(--mute)">${{esc(ms.real_media_not_applicable_reason)}}</span></div>`);
  }}
  const decs = ms.sourcing_decisions || [];
  if (decs.length) {{
    parts.push(`<div class="card">
      <h3 style="margin-top:0">Sourcing Decisions (${{decs.length}})</h3>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Target</th><th>Type</th><th>Strategy</th><th>Reason / Evidence</th></tr></thead>
        <tbody>${{decs.map(d => {{
          const href = safeHref(d.source_url);
          const local = d.local_url ? `<a href="${{esc(d.local_url)}}" target="_blank">local file</a>` : (d.local_path ? `<code>${{esc(d.local_path)}}</code>` : '');
          const src = href ? `<a href="${{href}}" target="_blank" rel="noopener">source</a>` : '';
          const fb = d.fallback_reason ? `<div style="color:var(--gold);margin-top:3px">Fallback: ${{esc(d.fallback_reason)}}</div>` : '';
          const qs = (d.search_queries && d.search_queries.length) ? `<div style="font-size:11.5px;color:var(--mute);margin-top:2px">Queries: ${{d.search_queries.map(q => `<code>${{esc(q)}}</code>`).join(' · ')}}</div>` : '';
          return `<tr>
            <td><b>${{esc(d.target)}}</b></td>
            <td><span class="kpill">${{esc(d.media_type)}}</span></td>
            <td><span class="kpill ${{stratClass(d.strategy)}}">${{esc(d.strategy)}}</span></td>
            <td>${{esc(d.reason)}}${{fb}}${{qs}}<div style="margin-top:3px;font-size:12px">${{[src, local, d.license_or_note ? esc(d.license_or_note) : ''].filter(Boolean).join(' · ')}}</div></td>
          </tr>`;
        }}).join('')}}</tbody>
      </table></div>
    </div>`);
  }}
  const facts = ms.verified_facts || [];
  if (facts.length) {{
    parts.push(`<details><summary>Verified Facts (${{facts.length}})</summary>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Fact</th><th>Source</th><th>Date</th></tr></thead>
        <tbody>${{facts.map(f => {{
          const href = safeHref(f.url);
          const s = href ? `<a href="${{href}}" target="_blank" rel="noopener">${{esc(f.source || f.url)}}</a>` : esc(f.source || '');
          return `<tr><td>${{esc(f.fact || JSON.stringify(f))}}</td><td>${{s}}</td><td>${{esc(f.checked_date || f.date || '')}}</td></tr>`;
        }}).join('')}}</tbody>
      </table></div>
    </details>`);
  }}
  const assets = ms.assets || [];
  if (assets.length) {{
    parts.push(`<details${{decs.length ? '' : ' open'}}><summary>Registered Media Assets (${{assets.length}})</summary>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th>Asset / Target</th><th>Type</th><th>Source / License</th></tr></thead>
        <tbody>${{assets.map(a => {{
          const href = safeHref(a.source_url || a.url);
          const label = a.target || a.name || a.local_path || a.path || '(asset)';
          const link = a.local_url ? `<a href="${{esc(a.local_url)}}" target="_blank">${{esc(label)}}</a>` : esc(label);
          return `<tr><td>${{link}}</td><td><span class="kpill">${{esc(a.media_type || a.type || a.method || '—')}}</span></td>
            <td>${{href ? `<a href="${{href}}" target="_blank" rel="noopener">source</a> · ` : ''}}${{esc(a.license || a.license_or_note || a.note || '')}}</td></tr>`;
        }}).join('')}}</tbody>
      </table></div>
    </details>`);
  }}
  $('x-media-sources').innerHTML = parts.length ? parts.join('') : missing('(media_sources.json is empty)');
}})();

// ---- scenes
$('x-scenes').innerHTML = (D.scenes && D.scenes.length) ? D.scenes.map(s => {{
  const scMeta = s.json && s.json.scene ? s.json.scene : {{}};
  const shotCnt = s.json && Array.isArray(s.json.shots) ? s.json.shots.length : null;
  const metaPills = [
    shotCnt != null ? `${{shotCnt}} shots` : '',
    scMeta.set_id ? `set: ${{scMeta.set_id}}` : '',
  ].filter(Boolean).join(' · ');
  return `<details><summary>${{esc(s.name)}}${{metaPills ? ' · ' + esc(metaPills) : ''}}</summary>
    ${{s.body ? `<div class="md">${{md(s.body)}}</div>` : '<div class="empty">(no markdown scene file)</div>'}}
    ${{s.json ? `<details style="margin-top:8px"><summary>Scene JSON</summary><div class="md"><pre>${{esc(JSON.stringify(s.json, null, 2))}}</pre></div></details>` : ''}}
  </details>`;
}}).join('') : missing('(no scenes/)');

// ---- entity grids (cast / movie-set / props)
const FM_PRIORITY = {{
  cast: ['age', 'gender', 'role', 'occupation', 'archetype', 'voice_style', 'visual_anchor'],
  set: ['time_of_day', 'season', 'lighting', 'color_grade', 'weather'],
  prop: ['state', 'material', 'owner'],
}};

const renderEntity = (e, pillar) => {{
  const portrait = e.images && e.images[0];
  const fm = e.frontmatter || {{}};
  const preferred = FM_PRIORITY[pillar] || [];
  const allKeys = Object.keys(fm).filter(k => k !== 'name' && fm[k]);
  const orderedKeys = [
    ...preferred.filter(k => allKeys.includes(k)),
    ...allKeys.filter(k => !preferred.includes(k)),
  ];
  return `<div class="entity">
    ${{portrait ? `<img src="${{esc(portrait)}}" alt="${{esc(e.name)}}">` : `<div style="height:180px;background:var(--bg);border-radius:6px;display:flex;align-items:center;justify-content:center;color:var(--mute)">no image</div>`}}
    <h4>${{esc(e.name)}}</h4>
    ${{orderedKeys.length ? `<div class="fm">${{orderedKeys.map(k => `<span><b>${{esc(k)}}</b>: ${{esc(fm[k])}}</span>`).join('')}}</div>` : ''}}
    ${{(e.audios || []).map(u => `<audio controls src="${{esc(u)}}"></audio>`).join('')}}
    ${{(e.videos || []).map(u => `<video controls preload="metadata" src="${{esc(u)}}"></video>`).join('')}}
    ${{e.body ? `<details><summary>card details</summary><div class="md">${{md(e.body)}}</div></details>` : ''}}
    ${{(e.images || []).length > 1 ? `<details><summary>${{e.images.length}} images</summary>${{e.images.map(u => `<img class="thumb" src="${{esc(u)}}">`).join('')}}</details>` : ''}}
  </div>`;
}};

const renderEntityGroups = (groups, fallbackItems, pillar, emptyMsg) => {{
  groups = (groups || []).filter(g => (g.entities || []).length > 0);
  if (!groups.length && (fallbackItems || []).length) {{
    return `<div class="grid">${{fallbackItems.map(e => renderEntity(e, pillar)).join('')}}</div>`;
  }}
  if (!groups.length) {{
    const exempt = D.plan && D.plan.allow_empty_assets
      ? ` (exempt: ${{D.plan.allow_empty_assets_reason || 'allow_empty_assets=true'}})`
      : '';
    return missing(emptyMsg + exempt);
  }}
  return groups.map(g => {{
    const items = g.entities || [];
    const manifest = g.manifest ? `<span>manifest · <code>${{esc(g.manifest)}}</code></span>` : '';
    const root = g.source_root ? `<span>folder · <code>${{esc(g.source_root)}}</code></span>` : '';
    return `<div class="scope-block">
      <div class="scope-head">
        <h3>${{esc(g.label || g.scope || 'Assets')}}</h3>
        <span class="scope-badge ${{esc(g.scope || '')}}">${{esc(g.scope || '')}}</span>
        <span class="kpill">${{items.length}} items</span>
      </div>
      ${{(root || manifest) ? `<div class="source-line">${{[root, manifest].filter(Boolean).join(' · ')}}</div>` : ''}}
      <div class="grid">${{items.map(e => renderEntity(e, pillar)).join('')}}</div>
    </div>`;
  }}).join('');
}};
$('x-cast').innerHTML = renderEntityGroups(D.cast_groups, D.cast, 'cast', '(no cast)');
$('x-sets').innerHTML = renderEntityGroups(D.set_groups, D.sets, 'set', '(no movie-set/)');
$('x-props').innerHTML = renderEntityGroups(D.prop_groups, D.props, 'prop', '(no props/)');

// ---- animatic
(() => {{
  const a = D.animatic;
  if (!a || !(a.panels || []).length) {{
    $('x-animatic').innerHTML = missing('(no storyboard-panels/panels.json)');
    return;
  }}
  const head = `<div class="scope-head">
    <span class="verdict ${{a.confirmed ? 'ACCEPT' : 'PENDING'}}">${{a.confirmed ? 'CONFIRMED' : 'UNCONFIRMED'}}</span>
    ${{a.model ? `<span class="kpill">model: ${{esc(a.model)}}</span>` : ''}}
    ${{a.size ? `<span class="kpill">${{esc(a.size)}}</span>` : ''}}
    <span class="kpill">${{a.panels.length}} panels</span>
  </div>`;
  const grid = `<div class="grid">${{a.panels.map(p => {{
    const img = p.images && p.images[0];
    const refs = (p.references || []).map(r => `<span class="kpill">${{esc((r.kind ? r.kind + ':' : '') + (r.name || ''))}}</span>`).join(' ');
    return `<div class="entity">
      ${{img ? `<img src="${{esc(img)}}" alt="${{esc(p.id)}}">` : `<div style="height:180px;background:var(--bg);border-radius:6px;display:flex;align-items:center;justify-content:center;color:var(--mute)">pending image</div>`}}
      <h4>${{esc(p.id || (p.shots || []).join(', '))}}</h4>
      ${{refs ? `<div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:4px">${{refs}}</div>` : ''}}
    </div>`;
  }}).join('')}}</div>`;
  $('x-animatic').innerHTML = head + grid;
}})();

// ---- bgm
$('x-bgm').innerHTML = (D.bgm || []).length
  ? D.bgm.map(b => `<div class="card"><b>${{esc(b.name)}}</b> ${{b.source ? `<span class="kpill">${{esc(b.source)}}</span>` : ''}}<br><audio controls src="${{esc(b.url)}}" style="width:100%;margin-top:6px"></audio></div>`).join('')
  : missing('(no bgm/)');

// ---- shots
const renderReview = (r) => {{
  if (!r) return missing('(no review)');
  const bd = r.breakdown && typeof r.breakdown === 'object' ? r.breakdown : {{}};
  const bdEntries = Object.entries(bd);
  const verdict = r.verdict || 'UNKNOWN';
  return `<div class="review">
    <div><span class="score">${{esc(r.score ?? '—')}}</span><span class="verdict ${{esc(verdict)}}">${{esc(verdict)}}</span></div>
    ${{bdEntries.length ? `<table>${{bdEntries.map(([k, v]) => `<tr><td>${{esc(k)}}</td><td>${{esc(v)}}</td></tr>`).join('')}}</table>` : ''}}
    ${{r.error ? `<div class="error-box" style="margin-top:8px">Error: ${{esc(r.error)}}</div>` : ''}}
    ${{r.critique ? `<details open><summary>critique</summary><div class="critique">${{esc(r.critique)}}</div></details>` : ''}}
  </div>`;
}};

const shotsHtml = (D.shots || []).map((shot, si) => {{
  const versions = shot.versions || [];
  const shotPromptBlock = shot.prompt
    ? `<details style="margin:8px 0"><summary>storyboard prompt (director's intent) · ${{(shot.prompt || '').length}} chars</summary><div class="md"><pre>${{esc(shot.prompt)}}</pre></div></details>`
    : '';
  const narrationBlock = shot.narration_text
    ? `<div style="font-size:12.5px;color:var(--mute);margin:4px 0 8px"><b>Narration:</b> ${{esc(shot.narration_text)}}</div>`
    : '';
  const animaticBlock = shot.animatic_url
    ? `<details style="margin:6px 0"><summary>approved animatic reference</summary><img class="thumb" src="${{esc(shot.animatic_url)}}" alt="${{esc(shot.id)}} animatic"></details>`
    : '';
  const shotHead = `<div class="shot-head">
      <span class="id">${{esc(shot.id)}}</span>
      ${{shot.status ? `<span class="verdict ${{esc(shot.status)}}">${{esc(shot.status)}}</span>` : ''}}
      ${{shot.method ? `<span class="pill method">${{esc(shot.method)}}</span>` : ''}}
      ${{shot.scene ? `<span class="pill">${{esc(shot.scene)}}</span>` : ''}}
      ${{shot.kind ? `<span class="pill">${{esc(shot.kind)}}</span>` : ''}}
      ${{shot.role ? `<span class="pill">${{esc(shot.role)}}</span>` : ''}}
      ${{shot.duration ? `<span class="pill">${{esc(shot.duration)}}s</span>` : ''}}
      ${{shot.rendered_by ? `<span class="pill">${{esc(shot.rendered_by)}}</span>` : ''}}
      ${{(shot.characters || []).map(c => `<span class="kpill">cast:${{esc(c)}}</span>`).join('')}}
      ${{shot.set_id ? `<span class="kpill">set:${{esc(shot.set_id)}}</span>` : ''}}
      ${{(shot.props || []).map(p => `<span class="kpill">prop:${{esc(p)}}</span>`).join('')}}
      ${{shot.narrative_purpose ? `<div class="purpose">${{esc(shot.narrative_purpose)}}</div>` : ''}}
    </div>`;
  if (!versions.length) {{
    return `<div class="shot">
      ${{shotHead}}
      ${{narrationBlock}}
      ${{animaticBlock}}
      ${{shotPromptBlock}}
      <div class="empty">(no clips yet — storyboard only)</div>
    </div>`;
  }}
  const winner = shot.winner_version;
  const tabs = versions.map(v => {{
    const cls = ['tab'];
    if (v.version === winner) cls.push('winner');
    if (v.status === 'FAILED' || !v.clip_url) cls.push('failed');
    return `<div class="${{cls.join(' ')}}" data-shot="${{si}}" data-ver="${{v.version}}">v${{v.version}}${{v.status === 'FAILED' ? ' ✕' : ''}}</div>`;
  }}).join('');

  const renderPromptBlock = (v) => {{
    const sent = v.sent_prompt;
    const rec = v.prompt;
    const same = (a, b) => (a || '').trim() === (b || '').trim();
    const out = [];
    if (sent) {{
      out.push(`<details><summary>prompt actually sent to model <span class="kpill">model_calls.jsonl</span></summary><div class="md"><pre>${{esc(sent)}}</pre></div></details>`);
    }}
    if (rec && !same(rec, sent)) {{
      const badge = sent
        ? `<span class="kpill" style="background:#5a3a00;color:#f0b429">differs from sent</span>`
        : `<span class="kpill">recorded by worker</span>`;
      out.push(`<details><summary>worker prompt ${{badge}}</summary><div class="md"><pre>${{esc(rec)}}</pre></div></details>`);
    }}
    return out.join('');
  }};

  const panels = versions.map(v => `<div class="version-panel" data-shot="${{si}}" data-ver="${{v.version}}" style="display:none">
    <div class="version-body">
      <div>
        ${{v.clip_url
          ? `<video controls preload="metadata" src="${{esc(v.clip_url)}}"></video>`
          : `<div class="error-box">No video produced for v${{esc(v.version)}} · status: ${{esc(v.status || 'FAILED')}}${{v.error ? ' · ' + esc(v.error) : ''}}</div>`}}
        ${{v.thumb_url ? `<details><summary>last frame</summary><img class="thumb" src="${{esc(v.thumb_url)}}"></details>` : ''}}
        ${{renderPromptBlock(v)}}
        ${{(v.task_id || v.provider) ? `<div style="font-size:11px;color:var(--mute);margin-top:6px">${{[v.provider ? 'provider: ' + esc(v.provider) : '', v.task_id ? 'task: ' + esc(v.task_id) : ''].filter(Boolean).join(' · ')}}</div>` : ''}}
      </div>
      <div>${{renderReview(v.review)}}</div>
    </div>
  </div>`).join('');
  return `<div class="shot">
    ${{shotHead}}
    ${{narrationBlock}}
    ${{animaticBlock}}
    ${{shotPromptBlock}}
    <div class="tabs">${{tabs}}</div>
    ${{panels}}
  </div>`;
}}).join('');
$('x-shots').innerHTML = shotsHtml || missing('(no shots)');

// activate winner (or last playable, or first) version on each shot
document.querySelectorAll('.shot').forEach((node) => {{
  const tabs = node.querySelectorAll('.tab');
  if (!tabs.length) return;
  const initial = Array.from(tabs).find(t => t.classList.contains('winner'))
    || Array.from(tabs).reverse().find(t => !t.classList.contains('failed'))
    || tabs[0];
  const activate = (ver) => {{
    node.querySelectorAll('.tab').forEach(t => t.classList.toggle('active', t.dataset.ver === String(ver)));
    node.querySelectorAll('.version-panel').forEach(p => p.style.display = (p.dataset.ver === String(ver)) ? '' : 'none');
  }};
  activate(initial.dataset.ver);
  tabs.forEach(t => t.addEventListener('click', () => activate(t.dataset.ver)));
}});

// ---- calls & 3.0 ledger events
(() => {{
  const parts = [];
  const calls = D.calls || {{}};
  const byShot = calls.by_shot || {{}};
  const shotKeys = Object.keys(byShot).sort();
  if (shotKeys.length) {{
    const rows = shotKeys.map(sid => {{
      const s = byShot[sid];
      const kinds = Object.entries(s.kinds).map(([k, v]) => `${{esc(k)}}:${{v}}`).join(' · ');
      return `<tr class="row call-row" data-shot="${{esc(sid)}}"><td>${{esc(sid)}}</td><td>${{s.count}}</td><td>${{(s.duration_ms / 1000).toFixed(2)}}s</td><td>${{kinds}}</td></tr>`;
    }}).join('');
    parts.push(`<div class="card">
      <div style="margin-bottom:10px;color:var(--mute);font-size:13px"><b>model_calls.jsonl</b> · total ${{calls.total}} calls — click a row for raw JSON</div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th>shot</th><th>count</th><th>duration</th><th>kinds</th></tr></thead><tbody>${{rows}}</tbody></table></div>
    </div>`);
  }}
  const events = D.events || [];
  if (events.length) {{
    const rows = events.map((ev, idx) => {{
      const ts = ev.time ? new Date(ev.time * 1000).toLocaleString() : '—';
      const detail = ev.detail && typeof ev.detail === 'object' ? JSON.stringify(ev.detail) : String(ev.detail || '');
      return `<tr class="row event-row" data-idx="${{idx}}"><td>${{esc(ts)}}</td><td>${{esc(ev.shot || '_project_')}}</td><td>${{esc(ev.provider || '—')}}</td><td><span class="kpill">${{esc(ev.stage || '—')}}</span></td><td style="color:var(--mute);max-width:360px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${{esc(detail)}}</td></tr>`;
    }}).join('');
    parts.push(`<div class="card">
      <div style="margin-bottom:10px;color:var(--mute);font-size:13px"><b>Ledger Events (production.db)</b> · ${{events.length}} events — click a row for detail</div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th>time</th><th>shot</th><th>provider</th><th>stage</th><th>detail</th></tr></thead><tbody>${{rows}}</tbody></table></div>
    </div>`);
  }}
  $('x-calls').innerHTML = parts.length ? parts.join('') : missing('(no logs/model_calls.jsonl or production.db events)');

  document.querySelectorAll('.call-row').forEach(r => r.addEventListener('click', () => {{
    const sid = r.dataset.shot;
    const recs = (calls.raw || []).filter(x => (x.shot_id || x.shot || '_project_') === sid);
    openModal(recs);
  }}));
  document.querySelectorAll('.event-row').forEach(r => r.addEventListener('click', () => {{
    openModal(events[Number(r.dataset.idx)]);
  }}));
}})();
</script>
</body>
</html>
"""


def _parse_viewer_args(ctx: ProductionContext, argv: list[str] | tuple[str, ...]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", default=ctx.project.name)
    ap.add_argument("--episode", default=ctx.episode.name)
    ap.add_argument("--no-open", action="store_true")
    return ap.parse_args(list(argv))


def _resolve_target_dirs(
    project: str,
    episode: str,
    ctx: ProductionContext | None = None,
) -> tuple[Path, Path, str]:
    ep_norm = normalize_episode_id(episode)
    active = ctx
    if active is None:
        try:
            active = current()
        except KeyError:
            active = None
    if active is not None and project == active.project.name:
        proj_dir = active.project
        if ep_norm == active.episode.name:
            return proj_dir, active.episode, ep_norm
    else:
        base = resolve_projects_dir(project)
        proj_dir = safe_workspace_path(base / project)
        if proj_dir.parent != base or proj_dir.name != project:
            raise ValueError("Project symlink escapes workspace")
    ep_dir = safe_workspace_path(proj_dir / ep_norm)
    if ep_dir != proj_dir / ep_norm:
        raise ValueError("Unsafe episode link")
    return proj_dir, ep_dir, ep_norm


def resolve_target_context(ctx: ProductionContext, argv: list[str] | tuple[str, ...]) -> ProductionContext:
    args = _parse_viewer_args(ctx, argv)
    proj_dir, ep_dir, _ = _resolve_target_dirs(args.project, args.episode, ctx)
    if proj_dir == ctx.project and ep_dir == ctx.episode:
        return ctx
    return ProductionContext(proj_dir, ep_dir, ctx.intent)


def render_viewer(
    project: str,
    episode: str,
    *,
    no_open: bool = True,
    quiet: bool = False,
    ctx: ProductionContext | None = None,
) -> Path:
    proj_dir, ep_dir, ep_norm = _resolve_target_dirs(project, episode, ctx)

    plan = _load_json(proj_dir / "creative_plan.json")
    storyboard = _load_json(ep_dir / "storyboard.json")
    db_data = _read_production_db(proj_dir, ep_norm)
    calls = _collect_calls(ep_dir)
    events = _collect_events(ep_dir, db_data)
    animatic = _collect_animatic(ep_dir, proj_dir)
    final_primary, final_candidates = _collect_final(ep_dir, project, ep_norm)

    premise_candidates = (
        ep_dir / "initialPrompt.md",
        ep_dir / "premise.md",
        proj_dir / "initialPrompt.md",
        proj_dir / "premise.md",
    )
    premise_text = None
    premise_source = None
    for cand in premise_candidates:
        text = _read_text(cand)
        if text and text.strip():
            premise_text = text
            premise_source = _path_source(cand, proj_dir)
            break

    lore_sections = _collect_lore_sections(proj_dir, ep_dir)
    cast_groups = _collect_entity_groups(
        proj_dir=proj_dir,
        ep_dir=ep_dir,
        folder_name="cast",
        md_name="cast.md",
        manifest_name="cast.json",
    )
    set_groups = _collect_entity_groups(
        proj_dir=proj_dir,
        ep_dir=ep_dir,
        folder_name="movie-set",
        md_name="set.md",
        manifest_name="movie_set.json",
    )
    prop_groups = _collect_entity_groups(
        proj_dir=proj_dir,
        ep_dir=ep_dir,
        folder_name="props",
        md_name="prop.md",
        manifest_name="props.json",
    )

    payload = {
        "version": VERSION,
        "project": project,
        "episode": ep_norm,
        "plan": plan if isinstance(plan, dict) else None,
        "pipeline": _collect_pipeline(proj_dir, ep_dir, plan, db_data),
        "premise": premise_text,
        "premise_source": premise_source,
        "lore": _read_text(proj_dir / "lore.md"),
        "lore_sections": lore_sections,
        "direction": _load_json(ep_dir / "direction.json"),
        "media_sources": _collect_media_sources(proj_dir, ep_dir),
        "script": _read_text(ep_dir / "script.md") or _read_text(ep_dir / "compiled_script.md"),
        "scenes": _collect_scenes(ep_dir),
        "cast_groups": cast_groups,
        "set_groups": set_groups,
        "prop_groups": prop_groups,
        "cast": _flatten_entity_groups(cast_groups),
        "sets": _flatten_entity_groups(set_groups),
        "props": _flatten_entity_groups(prop_groups),
        "animatic": animatic,
        "bgm": _collect_bgm(proj_dir, ep_dir),
        "shots": _collect_shots(
            ep_dir, proj_dir, storyboard,
            calls.get("sent_by_shot_ver"),
            (animatic or {}).get("by_shot"),
        ),
        "execution": _load_json(ep_dir / "execution_plan.json"),
        "sync_reports": {p.name: _load_json(p) for p in sorted((ep_dir / "sync_reports").glob("*.json"))},
        "calls": calls,
        "events": events,
        "final": final_primary,
        "final_candidates": final_candidates,
        "deliveries": _collect_deliveries(proj_dir, ep_dir, db_data),
    }

    ep_dir.mkdir(parents=True, exist_ok=True)
    out = ep_dir / "viewer.html"
    import tempfile
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ep_dir, prefix=".viewer.", suffix=".tmp", delete=False) as tf:
        tmp = Path(tf.name)
        try:
            tf.write(_html(payload))
            tf.flush()
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(out)
    if not quiet:
        print(f"[viewer] wrote {out}")

    if not no_open and platform.system() == "Darwin":
        try:
            subprocess.run(["open", str(out)], check=False)
        except Exception as e:
            print(f"[viewer] open failed: {e}", file=sys.stderr)
    return out


def refresh(ctx: ProductionContext | None = None, *, quiet: bool = True) -> Path | None:
    """Best-effort silent refresh for milestone hooks; never fails or writes to stdout."""
    if not auto_viewer():
        return None
    try:
        active = ctx or current()
        return render_viewer(active.project.name, active.episode.name, no_open=True, quiet=quiet, ctx=active)
    except Exception as e:
        print(f"[viewer] auto-refresh skipped: {e}", file=sys.stderr)
        return None


def run_viewer(ctx: ProductionContext, argv: list[str] | tuple[str, ...]) -> int:
    args = _parse_viewer_args(ctx, argv)
    render_viewer(args.project, args.episode, no_open=args.no_open, quiet=False, ctx=ctx)
    return 0
