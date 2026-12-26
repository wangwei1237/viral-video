"""Shared leaf media primitives: image framing and SRT/ASS cue parsing & timestamp formatting."""
from __future__ import annotations

import re
from typing import Any


def frame_image(img: Any, target_w: int, target_h: int, fit: str) -> Any:
    from PIL import Image, ImageFilter, ImageOps

    img = ImageOps.exif_transpose(img).convert("RGB")
    if fit == "keep":
        return img
    if fit == "cover":
        return ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35))
    if fit == "contain":
        bg = ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=max(18, round(min(target_w, target_h) / 36))))
        fg = ImageOps.contain(img, (target_w, target_h), method=Image.Resampling.LANCZOS)
        bg.paste(fg, ((target_w - fg.width) // 2, (target_h - fg.height) // 2))
        return bg
    raise ValueError(f"Unsupported fit mode: {fit}")


def format_ass_timestamp(t: float) -> str:
    h, r = divmod(round(t * 100), 360000)
    m, r = divmod(r, 6000)
    return f"{h}:{m:02}:{r // 100:02}.{r % 100:02}"


def format_srt_timestamp(s: float) -> str:
    m, ms = divmod(round(s * 1000), 60000)
    return f"{m // 60:02}:{m % 60:02}:{ms // 1000:02},{ms % 1000:03}"


def parse_srt_seconds(s: str) -> float:
    h, m, t = s.strip().replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(t)


def parse_srt_cues(srt_text: str, max_duration: float) -> list[tuple[float, float, str]]:
    cues: list[tuple[float, float, str]] = []
    if not srt_text.strip():
        return cues
    for block in re.split(r"\n\s*\n", srt_text.strip()):
        lines = block.strip().splitlines()
        if lines[0].isdigit():
            lines.pop(0)
        a, z = map(parse_srt_seconds, lines[0].split("-->"))
        text = "".join(lines[1:]).strip()
        if (
            not text
            or len(text) > 14
            or any(c in text for c in "{}\\<>")
            or not 0 <= a < z <= max_duration + 0.03
            or (cues and a < cues[-1][1])
        ):
            raise ValueError(f"Fix timing, split at phrase boundary or remove markup: {block}")
        cues.append((a, z, text))
    return cues
