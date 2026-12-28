"""Project-local SQLite persistence, file locks, relative path encoding, and workspace relocation."""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from viral_video.core.settings import safe_workspace_path

SCHEMA_VERSION = 400
TABLES = {
    "state": ("id INTEGER,body TEXT NOT NULL", "id"),
    "events": ("ts REAL,shot TEXT,provider TEXT,stage TEXT,data TEXT", ""),
    "jobs": ("shot TEXT,body TEXT NOT NULL", "shot"),
    "counts": ("shot TEXT,fingerprint TEXT,n INTEGER", "shot,fingerprint"),
    "reservations": ("seq INTEGER,body TEXT NOT NULL", "seq"),
    "tasks": ("id TEXT,shot TEXT,provider TEXT,plan TEXT,phase TEXT,remote TEXT,details TEXT,created REAL", "id"),
    "artifacts": ("kind TEXT,shot TEXT,body TEXT", "kind,shot"),
    "exports": ("kind TEXT,dirty INTEGER", "kind"),
    "receipts": ("stage TEXT,data TEXT", "stage"),
}


def safe(path: Path | str) -> Path:
    return safe_workspace_path(path)


@contextmanager
def lock(path: Path | str):
    safe(path)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(str(p) + ".lock", "a+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def paths(value: Any, old: str, new: str) -> Any:
    if isinstance(value, str):
        return new + value[len(old):] if value == old or value.startswith(old + "/") else value
    if isinstance(value, list):
        return [paths(x, old, new) for x in value]
    if isinstance(value, dict):
        return {paths(k, old, new): paths(v, old, new) for k, v in value.items()}
    return value


def encode(ep: Path, value: Any) -> str:
    return json.dumps(paths(value, str(ep.parent.resolve()), "@project"), ensure_ascii=False, allow_nan=False)


def decode(ep: Path, value: str) -> Any:
    return paths(json.loads(value), "@project", str(ep.parent.resolve()))


def _init_schema(db: sqlite3.Connection) -> None:
    for name, (columns, key) in TABLES.items():
        pk = ", PRIMARY KEY(episode," + key + ")" if key else ""
        db.execute(f"CREATE TABLE IF NOT EXISTS {name}(episode TEXT NOT NULL,{columns}{pk})")
    db.execute(
        "CREATE TABLE IF NOT EXISTS inspections("
        "seq INTEGER PRIMARY KEY,episode TEXT,stage TEXT,signature TEXT,status TEXT,body TEXT,created REAL)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS inspection_stage ON inspections(episode,stage,seq)")
    db.execute("CREATE INDEX IF NOT EXISTS event_episode ON events(episode)")
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


@contextmanager
def connect(ep: Path | str):
    ep_path = Path(ep).absolute()
    if not re.fullmatch(r"episode-[0-9]+", ep_path.name):
        raise ValueError("Expected episode-NNN")
    safe(ep_path)
    if ep_path.is_symlink():
        raise ValueError("Invalid episode")
    ep_path.mkdir(parents=True, exist_ok=True)
    project = ep_path.parent.resolve()
    db_path = project / "production.db"
    if db_path.is_symlink():
        raise ValueError("Database must be local")
    if not db_path.exists():
        fd = os.open(db_path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
    db = sqlite3.connect(db_path, timeout=30)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            with db:
                db.execute("BEGIN IMMEDIATE")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 300, SCHEMA_VERSION):
                    raise ValueError(f"Unsupported project schema version: {version}")
                if version == 0 and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                    raise ValueError("Unrecognized database at project root")
                _init_schema(db)
        with db:
            yield db
    finally:
        db.close()


def relocate(project: Path | str, old: Path | str) -> dict[str, Any]:
    """Rewrite project-owned absolute path references when relocating a workspace directory."""
    proj = safe(project)
    old_str = str(Path(old).expanduser().resolve())
    if old_str == str(proj) or old_str == "/":
        raise ValueError("Specify previous absolute project root")
    selected = [proj / f for f in ("creative_plan.json", "media_sources.json")]
    for ep in proj.glob("episode-*"):
        if not ep.is_dir() or ep.is_symlink():
            continue
        selected.extend(
            ep / name
            for name in (
                "production_state.json",
                "shot_registry.json",
                "shots_state.json",
                "production_plan.json",
                "audio_plan.json",
                "voice_plan.json",
                "mix_plan.json",
                "cast.json",
                "props.json",
                "movie_set.json",
                "storyboard-panels/panels.json",
                "storyboard.json",
                "production_report.json",
            )
        )
        selected.extend((ep / "scenes").glob("scene-*.json"))
    changes: dict[Path, Any] = {}
    for path in selected:
        if not path.is_file():
            continue
        if not path.resolve().is_relative_to(proj):
            raise ValueError("External manifest")
        value = json.loads(path.read_text(encoding="utf-8"))
        updated = paths(value, old_str, str(proj))
        if updated != value:
            changes[path] = updated

    def _atomic_dump(path: Path, value: Any) -> None:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
            json.dump(value, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        Path(f.name).replace(path)

    folder = Path(tempfile.mkdtemp(prefix="before-move-", dir=proj))
    for path in changes:
        backup = folder / path.relative_to(proj)
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
    try:
        for path, value in changes.items():
            _atomic_dump(path, value)
    except Exception:
        for path in changes:
            shutil.copy2(folder / path.relative_to(proj), path)
        raise
    return dict(updated=len(changes), backup=str(folder), next="compile and recheck approvals")
