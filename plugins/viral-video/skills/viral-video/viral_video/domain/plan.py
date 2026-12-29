"""Pure creative plan specification, video dimensions, production mode, and content hashing."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

DEFAULT_RATIO = "9:16"
DEFAULT_RESOLUTION = "720P"
DEFAULT_MAX_DURATION = 60
VALID_MODES = frozenset({"drama", "cinematic", "documentary", "educational", "commercial", "atmospheric"})
SUBTITLE_ONLY_KEYS = ("subtitle_options",)
# Retain `gate_profile` in excluded keys so legacy projects with that key keep stable plan hashes.
NON_CORE_PLAN_KEYS = frozenset({"subtitle_options", "gate_profile"})
CREATIVE_ELABORATION_KEYS = frozenset({
    "title",
    "audience",
    "selection_rationale",
    "hook",
    "emotional_arc",
    "shot_count",
    "sound_and_music",
    "secondary_segments",
})
PRE_CREATIVE_STAGES = frozenset({"research", "facts"})
_RES_SHORT = {"2K": 1440, "4K": 2160}


def _even(n: float) -> int:
    return max(2, int(round(n / 2)) * 2)


def normalise_ratio(raw: str | None) -> tuple[str, int, int]:
    text = (DEFAULT_RATIO if raw is None else str(raw)).strip() or DEFAULT_RATIO
    m = re.fullmatch(r"(\d+)\s*[:/]\s*(\d+)", text)
    if not m:
        raise ValueError(f"Invalid ratio: {raw!r}")
    rw, rh = int(m.group(1)), int(m.group(2))
    if rw <= 0 or rh <= 0:
        raise ValueError(f"Invalid ratio: {raw!r}")
    return f"{rw}:{rh}", rw, rh


def normalise_resolution(raw: str | None) -> tuple[str, int | tuple[int, int]]:
    text = (DEFAULT_RESOLUTION if raw is None else str(raw)).strip() or DEFAULT_RESOLUTION
    m_wh = re.fullmatch(r"(\d+)\s*[xX×]\s*(\d+)", text)
    if m_wh:
        w, h = int(m_wh.group(1)), int(m_wh.group(2))
        if w < 16 or h < 16 or w % 2 or h % 2:
            raise ValueError(f"Invalid resolution dimensions: {raw!r}")
        return f"{min(w, h)}P", (w, h)
    up = text.upper()
    if up in _RES_SHORT:
        return up, _RES_SHORT[up]
    m_p = re.fullmatch(r"(\d+)[pP]", text)
    if m_p:
        short = int(m_p.group(1))
        if not 144 <= short <= 4320:
            raise ValueError(f"Invalid resolution: {raw!r}")
        return f"{short}P", short
    raise ValueError(f"Invalid resolution: {raw!r}")


def video_spec(p: dict) -> dict:
    dur = p.get("duration")
    if type(dur) not in (int, float) or dur <= 0:
        raise ValueError("duration")
    max_dur = p.get("max_duration")
    if max_dur is not None:
        if type(max_dur) not in (int, float) or max_dur < dur:
            raise ValueError("max_duration")
        max_dur = float(max_dur)
    else:
        max_dur = float(DEFAULT_MAX_DURATION if dur <= DEFAULT_MAX_DURATION else round(max(dur * 1.15, dur + 5), 2))
    ratio, rw, rh = normalise_ratio(p.get("ratio"))
    res_label, res_val = normalise_resolution(p.get("resolution"))
    if isinstance(res_val, tuple):
        w, h = res_val
        if abs((w / h) - (rw / rh)) / (rw / rh) > 0.02:
            raise ValueError(f"resolution {w}x{h} conflicts with ratio {ratio}")
    else:
        short = res_val
        if rw <= rh:
            w, h = _even(short), _even(short * rh / rw)
        else:
            w, h = _even(short * rw / rh), _even(short)
    if rw <= rh:
        cw, ch = 720, _even(720 * rh / rw)
    else:
        cw, ch = _even(720 * rw / rh), 720
    return dict(
        ratio=ratio,
        ratio_w=rw,
        ratio_h=rh,
        resolution=res_label,
        width=w,
        height=h,
        canvas_w=cw,
        canvas_h=ch,
        duration=dur,
        max_duration=max_dur,
    )


def mode(p: dict) -> str:
    main = p["primary"]
    aux = p["secondary"]
    if (
        main not in VALID_MODES
        or not isinstance(aux, list)
        or len(aux) > 2
        or len(set(aux + [main])) != len(aux) + 1
        or not set(aux) <= VALID_MODES
    ):
        raise ValueError("Invalid creative modes")
    for key in ("dialogue", "narration", "subtitles"):
        if type(p[key]) is not bool:
            raise ValueError(key)
    video_spec(p)
    actual = "narration" if p["narration"] else "drama"
    if p["production_mode"] != actual:
        raise ValueError("production_mode conflicts with narration")
    return actual


def plan_hash(plan_or_path: dict | Path, *, include_subtitles: bool = False, stage: str | None = None) -> str:
    raw = json.loads(Path(plan_or_path).read_text(encoding="utf-8")) if isinstance(plan_or_path, (str, Path)) else plan_or_path
    if isinstance(raw, dict):
        excluded: set[str] = set()
        if not include_subtitles:
            excluded.update(NON_CORE_PLAN_KEYS)
        else:
            excluded.add("gate_profile")
        if stage in PRE_CREATIVE_STAGES:
            excluded.update(CREATIVE_ELABORATION_KEYS)
        raw = {k: v for k, v in raw.items() if k not in excluded}
    return hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
