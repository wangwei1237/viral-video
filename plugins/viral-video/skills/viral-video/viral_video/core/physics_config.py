"""Shared configuration boundary for creation and storage. Domain functions are injected."""
from __future__ import annotations

import json
from pathlib import Path

from viral_video.core import settings


def load(project: Path | None, merge):
    layers = [None]
    sources = []
    for scope, root in (("builtin", settings.SKILL_ROOT / "config"), ("user", settings.config_dir()), ("project", project)):
        if root is None:
            continue
        path = root / "physics_rules.json"
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{path} must contain a JSON object")
        if scope == "builtin":
            layers[0] = data
        else:
            layers.append(data)
        sources.append(f"{scope}:{path}")
    return merge(*layers), sources
