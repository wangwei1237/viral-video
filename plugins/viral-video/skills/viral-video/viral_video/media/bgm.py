"""Two-tier BGM (background music) track discovery and resolution."""
from __future__ import annotations

from pathlib import Path

BGM_FOLDER = "bgm"
BGM_AUDIO_EXTS: frozenset[str] = frozenset({".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"})


def _scan(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return [p for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() in BGM_AUDIO_EXTS]


def discover(project_dir: Path, episode_dir: Path) -> list[dict]:
    """Return all BGM tracks visible to one episode (episode tier overrides project tier)."""
    seen: dict[str, dict] = {}
    for p in _scan(project_dir / BGM_FOLDER):
        seen[p.stem] = {"name": p.stem, "file": p.name, "path": str(p), "source": "project", "size_bytes": p.stat().st_size}
    for p in _scan(episode_dir / BGM_FOLDER):
        seen[p.stem] = {"name": p.stem, "file": p.name, "path": str(p), "source": "episode", "size_bytes": p.stat().st_size}
    return list(seen.values())


def resolve_track(project_dir: Path, episode_dir: Path, name: str | None) -> Path | None:
    """Resolve a BGM track stem or filename across episode then project BGM directories."""
    if not name:
        return None
    stem = Path(name).stem
    for tier_dir in (episode_dir / BGM_FOLDER, project_dir / BGM_FOLDER):
        if not tier_dir.is_dir():
            continue
        for p in tier_dir.iterdir():
            if p.is_file() and p.suffix.lower() in BGM_AUDIO_EXTS and p.stem == stem:
                return p
    return None
