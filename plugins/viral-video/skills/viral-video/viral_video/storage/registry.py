"""Project-local file registry, input fingerprinting, and local shot candidate registration."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from viral_video.domain.plan import plan_hash
from viral_video.probing.media import probe_video
from viral_video.storage import ledger
from viral_video.storage.database import lock


def sha(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read(path: Path | str, default: Any = None) -> Any:
    p = Path(path)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except PermissionError as exc:
        raise PermissionError(f"Cannot read JSON file '{p}': {exc}") from exc


def write(path: Path | str, value: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=p.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(p)


def manifest(path: Path | str, record: dict[str, Any]) -> None:
    p = Path(path)
    with lock(p):
        data = read(p, {} if p.name == "media_sources.json" else [])
        if isinstance(data, list) and p.name == "media_sources.json":
            data = {"assets": data}
        entries = data.setdefault("assets", []) if isinstance(data, dict) else data
        if not isinstance(entries, list):
            raise ValueError("Invalid asset list")
        item = dict(record)
        local = Path(item["local_path"])
        if local.is_file():
            item["sha256"] = sha(local)
        entries[:] = [e for e in entries if e.get("local_path") != item["local_path"]]
        entries.append(item)
        write(p, data)


def valid(sid: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", sid):
        raise ValueError("Invalid shot ID")
    return sid


def probe(path: Path | str) -> dict[str, Any]:
    return probe_video(path)


def project_inputs(project: Path, ep: Path) -> dict[str, str]:
    """Compute deterministic content fingerprint of all compile-relevant project/episode inputs."""
    candidates = [project / "creative_plan.json", project / "media_sources.json", project / "lore.md"]
    candidates += [ep / n for n in ("cast.json", "movie_set.json", "props.json", "production_plan.json")]
    candidates += list((ep / "scenes").glob("scene-*.*"))
    for root in (project, ep):
        for name in ("cast", "movie-set", "props"):
            folder = root / name
            if folder.is_dir():
                candidates.extend(f for f in folder.rglob("*") if f.is_file() and not f.name.startswith("."))
    result: dict[str, str] = {}
    plan_path = (project / "creative_plan.json").resolve()
    for f in sorted(candidates):
        if not f.is_file():
            continue
        key = str(f.relative_to(project))
        result[key] = plan_hash(f, include_subtitles=False) if f.resolve() == plan_path else sha(f)
    return result


def register(ep: Path, sid: str, clip: Path, source: str | Path, method: str, *, motion_info: dict | None = None) -> dict[str, Any]:
    valid(sid)
    ep = ep.resolve()
    reg = ep / "shot_registry.json"
    with lock(ep / "production_state.json"), lock(reg):
        data = ledger.artifacts(reg)
        history = data.setdefault(sid, [])
        digest = sha(clip)
        if history and history[-1]["sha256"] == digest and Path(history[-1]["path"]).is_file() and sha(history[-1]["path"]) == digest:
            return history[-1]
        info = probe(clip)
        out = ep / "viral-clips" / sid / (digest + ".mp4")
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as f:
            tmp = Path(f.name)
        try:
            shutil.copyfile(clip, tmp)
            if sha(tmp) != digest:
                raise ValueError("Source changed during import")
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
        item = dict(
            shot_id=sid,
            version=len(history) + 1,
            path=str(out),
            sha256=digest,
            source=str(source),
            method=method,
            review={"verdict": "PENDING"},
            **info,
        )
        if motion_info is not None:
            item["motion_info"] = motion_info
        history.append(item)
        ledger.save_artifacts(reg, data)
        return item


def review(ep: Path, sid: str, version: int, score: float, note: str, binding: str) -> dict[str, Any]:
    if not note.strip() or not 0 <= score <= 10:
        raise ValueError("Review needs score 0–10 and evidence")
    reg = ep / "shot_registry.json"
    with lock(reg):
        data = ledger.artifacts(reg)
        row = data[sid][-1]
        if row["version"] != version or sha(row["path"]) != row["sha256"]:
            raise ValueError("Stale review")
        row["review"] = dict(binding=binding, score=score, critique=note, verdict="ACCEPT" if score >= 7 else "REJECT")
        ledger.save_artifacts(reg, data)
        return row
