"""Pure style resolution from the creative plan and declarative style registry."""
from __future__ import annotations

import json
from pathlib import Path

from viral_video.core.settings import SKILL_ROOT
from viral_video.domain.plan import mode, video_spec


def resolve(p: dict, *, root: Path = SKILL_ROOT) -> dict:
    mode(p)
    spec = video_spec(p)
    key = p.get("style_id", "custom")
    registry = json.loads((root / "config/style_registry.json").read_text(encoding="utf-8"))
    if key not in registry:
        raise ValueError("Unknown style_id")
    if key != "custom":
        cfg = json.loads((root / "styles" / key / "style.json").read_text(encoding="utf-8"))
    else:
        cfg = dict(id=key, subtitle=dict(renderer="ass"), sync_ms=100)
    cfg["primary"] = p["primary"]
    cfg["secondary"] = p["secondary"]
    cfg["style_brief"] = p.get("style_brief", "")
    cfg["video"] = spec
    sub = cfg["subtitle"]
    if "y" in sub and spec["canvas_h"] != 1280:
        sub["y"] = round(sub["y"] * spec["canvas_h"] / 1280)
    for k in ("marquee", "scanlines", "renderer"):
        if k in p.get("subtitle_options", {}):
            sub[k] = p["subtitle_options"][k]
    if not p["subtitles"] or not (p["dialogue"] or p["narration"]):
        sub["renderer"] = "none"
    if sub["renderer"] not in ("ass", "none") and not (sub["renderer"] == "html" and key == "y2k-tv-commercial"):
        raise ValueError("Unsupported renderer")
    return cfg
