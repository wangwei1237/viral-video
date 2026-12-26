"""Bind animatic approval to the exact compiled shots and reference images."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def signatures(ep: Path) -> dict[str, str]:
    panel = ep / "storyboard-panels"
    manifest = json.loads((panel / "panels.json").read_text(encoding="utf-8"))
    sb = json.loads((ep / "storyboard.json").read_text(encoding="utf-8"))
    shots = {s["id"]: s for s in sb["shots"]}
    result: dict[str, str] = {}
    for item in manifest["panels"]:
        images = item.get("images", [])
        if not images:
            continue
        for sid in item["shots"]:
            h = hashlib.sha256(json.dumps(shots[sid], sort_keys=True).encode("utf-8"))
            for path in images:
                h.update(Path(path).read_bytes())
            result[sid] = h.hexdigest()
    return result


def ready(ep: Path, ids: list[str] | tuple[str, ...]) -> bool:
    try:
        saved = json.loads((ep / "storyboard-panels/CONFIRMED").read_text(encoding="utf-8"))
        current = signatures(ep)
        return all(sid in current and saved.get(sid) == current[sid] for sid in ids)
    except (OSError, ValueError, KeyError):
        return False


def confirm_panels(ep: Path) -> Path:
    panel_dir = ep / "storyboard-panels"
    manifest_path = panel_dir / "panels.json"
    if not manifest_path.exists():
        raise ValueError(f"{manifest_path} missing. Run `viral <PROJECT> storyboard animatic` first.")
    approved = signatures(ep)
    if not approved:
        raise ValueError("No panel images")
    confirm_path = panel_dir / "CONFIRMED"
    confirm_path.write_text(json.dumps(approved), encoding="utf-8")
    return panel_dir


def unconfirm_panels(ep: Path) -> Path:
    confirm_path = ep / "storyboard-panels" / "CONFIRMED"
    if confirm_path.exists():
        confirm_path.unlink()
    return confirm_path
