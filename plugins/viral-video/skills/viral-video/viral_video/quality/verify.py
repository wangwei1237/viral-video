"""Verify delivered MP4 against creative_plan.json video specs (defaults: 720x1280, <=60s)."""
from __future__ import annotations

import json
from pathlib import Path

from viral_video.domain.plan import video_spec
from viral_video.probing.media import verify_mp4_spec, verify_video_decode


def verify_delivery_mp4(mp4_path: Path | str, plan_or_path: dict | Path | str | None = None) -> dict[str, bool]:
    p = Path(mp4_path)
    if isinstance(plan_or_path, dict):
        spec = video_spec(plan_or_path)
        target_w, target_h, max_dur = spec["width"], spec["height"], spec["max_duration"]
    else:
        plan_path = Path(plan_or_path) if plan_or_path is not None else p.with_name("creative_plan.json")
        if plan_path.exists():
            spec = video_spec(json.loads(plan_path.read_text(encoding="utf-8")))
            target_w, target_h, max_dur = spec["width"], spec["height"], spec["max_duration"]
        else:
            target_w, target_h, max_dur = 720, 1280, 60.0

    checks = verify_mp4_spec(p, target_w=target_w, target_h=target_h, max_dur=max_dur)
    if not all(checks.values()):
        raise ValueError(f"Delivery verification failed for {p.name}: {json.dumps(checks)}")
    verify_video_decode(p, video_only=False)
    return checks
