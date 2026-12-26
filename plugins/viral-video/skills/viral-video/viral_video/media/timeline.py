"""Unified audiovisual timeline initialization and timed caption/cue synchronization."""
from __future__ import annotations

import hashlib
import json
import subprocess as sp
from pathlib import Path
from typing import Any

from viral_video.domain.style import resolve
from viral_video.media.primitives import format_srt_timestamp, parse_srt_cues


def _save(p: Path | str, obj: Any) -> None:
    Path(p).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def sync_timeline(plan_or_path: dict | Path | str, src_master: Path | str, *, init: bool = False) -> str:
    plan = (
        json.loads(Path(plan_or_path).read_text(encoding="utf-8"))
        if not isinstance(plan_or_path, dict)
        else plan_or_path
    )
    cfg = resolve(plan)
    sub = cfg["subtitle"]
    renderer = sub["renderer"]
    f = Path("timeline.json")
    src = Path(src_master)

    d = json.loads(sp.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(src)], text=True))
    v, a = [next(x for x in d["streams"] if x["codec_type"] == t) for t in ("video", "audio")]
    duration = float(v["duration"])
    if abs(duration - float(a["duration"])) > 0.1 or abs(float(v.get("start_time", 0)) - float(a.get("start_time", 0))) > 0.05:
        raise ValueError("Align master A/V before export")

    base = dict(master_sha256=hashlib.sha256(src.read_bytes()).hexdigest(), fps=30, duration=duration, style_id=cfg["id"])
    if init:
        if f.exists():
            raise FileExistsError(f)
        rows = []
        if renderer != "none":
            for i, (s, e, t) in enumerate(parse_srt_cues(Path("speech.srt").read_text(encoding="utf-8-sig"), duration)):
                rows.append(dict(id=i + 1, s=s, e=e, voice=t, shot="", accent=s, subtitle=dict(text=t), sfx=[], music=""))
        index = src.with_suffix(".shots.json")
        shots = json.loads(index.read_text(encoding="utf-8")) if index.exists() else []
        for row in rows:
            row["shot"] = next((i["shot"] for i in shots if i["start"] <= row["s"] < i["end"]), "")
        _save(f, dict(**base, shots=shots, segments=rows))
        _save("resolved_style.json", cfg)
        return renderer

    if not f.exists():
        if cfg["id"] != "custom":
            raise ValueError("Initialize timeline (`run timeline`) before delivery")
        return renderer

    tl = json.loads(f.read_text(encoding="utf-8"))
    if any(tl.get(k) != x for k, x in base.items()):
        raise ValueError("Stale master or style: re-align timeline")

    cues = []
    lines = []
    last = 0.0
    for i, row in enumerate(tl["segments"], 1):
        s, e, t = row["s"], row["e"], row["voice"]
        if not (last <= s < e <= duration + 0.03 and t.strip() and "\n" not in t):
            raise ValueError(f"Invalid segment {i}")
        for event in row.get("sfx", []):
            if not 0 <= event["time"] < duration:
                raise ValueError(f"Invalid SFX time {i}")
            if event.get("on_accent") and abs(event["time"] - row["accent"]) * 1000 > cfg["sync_ms"] + 0.001:
                raise ValueError(f"SFX accent mismatch {i}")
        last = e
        lines.append(f"{i}\n{format_srt_timestamp(s)} --> {format_srt_timestamp(e)}\n{t}\n")
        if renderer != "html":
            continue
        c = dict(pal="blue", rib=False, y=sub["y"], stickers=[])
        c.update(row["subtitle"])
        accent = row["accent"]
        c.setdefault("s", accent)
        c.setdefault("e", e)
        ch = cfg["video"]["canvas_h"]
        y_min, y_max = (150, 1050) if ch == 1280 else (round(ch * 0.10), round(ch * 0.92))
        if not (
            s <= accent < e
            and 0 <= c["s"] < c["e"] <= duration + 0.03
            and abs(c["s"] - accent) * 1000 <= cfg["sync_ms"] + 0.001
            and (not cues or cues[-1]["e"] <= c["s"])
            and 0 < len(c["text"].strip()) <= sub["max_chars"]
            and c["pal"] in ("blue", "gold")
            and y_min <= c["y"] <= y_max
        ):
            raise ValueError(f"Check wordart length, position, overlap or accent at {i}")
        cues.append(c)

    if renderer != "none" and not lines:
        raise ValueError("No speech cues")
    if lines:
        Path("speech.srt").write_text("\n".join(lines), encoding="utf-8")
    if cues:
        _save("y2k_cues.json", cues)
    _save("resolved_style.json", cfg)
    return renderer
