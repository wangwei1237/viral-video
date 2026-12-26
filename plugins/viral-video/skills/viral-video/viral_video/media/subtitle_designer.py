"""Adaptive ASS subtitle candidate sampling, preview sheet generation, and ASS export."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess as sp
from pathlib import Path
from typing import Any

from viral_video.core.settings import SKILL_ROOT
from viral_video.domain.plan import mode, video_spec
from viral_video.media.primitives import format_ass_timestamp, parse_srt_cues
from viral_video.probing.media import probe_duration


def _ff(*args: Any) -> None:
    sp.run(["ffmpeg", "-loglevel", "error", "-y", *map(str, args)], check=True)


def _layout(spec: dict[str, Any]) -> tuple[int, int, tuple[int, int], tuple[int, ...], int]:
    cw, ch = spec["canvas_w"], spec["canvas_h"]
    if (cw, ch) == (720, 1280):
        return cw, ch, (180, 990), (968, 868, 752, 330), 74
    return (
        cw,
        ch,
        (round(ch * 0.10), round(ch * 0.92)),
        (round(ch * 0.86), round(ch * 0.78), round(ch * 0.66), round(ch * 0.18)),
        round(cw * 0.10),
    )


def _write_ass(
    cues: list[tuple[float, float, str]],
    style: list[Any],
    rows: list[dict[str, Any]],
    path: Path | str,
    *,
    canvas: tuple[int, int] = (720, 1280),
    y_bounds: tuple[int, int] = (180, 990),
) -> None:
    font, size, color, bold = style
    if not 28 <= size <= 40 or not re.fullmatch(r"[a-fA-F0-9]{6}", color) or re.search(r"[,\n\r]", font):
        raise ValueError(style)
    cw, ch = canvas
    cx = cw // 2
    y_min, y_max = y_bounds
    rgb = color[4:] + color[2:4] + color[:2]
    out = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {cw}
PlayResY: {ch}
ScaledBorderAndShadow: yes
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Base,{font},{size},&H00{rgb},&H00FFFFFF,&H00131210,&H80000000,{-int(bold)},0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    for (a, b, t), r in zip(cues, rows):
        y, edge, shadow = r["y"], r["outline"], r["shadow"]
        if not (y_min <= y <= y_max and 1 <= edge <= 4 and 0 <= shadow <= 2):
            raise ValueError(r)
        out += f"Dialogue: 0,{format_ass_timestamp(a)},{format_ass_timestamp(b)},Base,,0,0,0,,{{\\pos({cx},{y})\\bord{edge}\\shad{shadow}}}{t}\n"
    Path(path).write_text(out, encoding="utf-8")


def _sheet(images: list[Any], cols: int, name: str) -> None:
    from PIL import Image

    w, h = images[0].size
    dst = Image.new("RGB", (cols * w, ((len(images) + cols - 1) // cols) * h))
    for i, img in enumerate(images):
        dst.paste(img, (i % cols * w, i // cols * h))
    dst.save(name)


def run_subtitles(plan_or_path: dict | Path | str, src_master: Path | str, action: str) -> None:
    plan = (
        json.loads(Path(plan_or_path).read_text(encoding="utf-8"))
        if not isinstance(plan_or_path, dict)
        else plan_or_path
    )
    mode(plan)
    if not plan["subtitles"] or not (plan["narration"] or plan["dialogue"]):
        return
    spec = video_spec(plan)
    cw, ch, y_bounds, y_choices, x_pad = _layout(spec)
    cfg = json.loads((SKILL_ROOT / "config/subtitle_presets.json").read_text(encoding="utf-8"))
    if Path("subtitle_candidates.json").exists():
        cfg.update(json.loads(Path("subtitle_candidates.json").read_text(encoding="utf-8")))
    names = cfg["order"][plan["primary"]]
    if len(set(names)) != 3 or len(names) != 3:
        raise ValueError("Choose 3 styles")

    src = Path(src_master)
    dur = probe_duration(src)
    cues = parse_srt_cues(Path("speech.srt").read_text(encoding="utf-8-sig"), dur)
    key = hashlib.sha256(src.read_bytes() + str((cues, cfg, plan)).encode("utf-8")).hexdigest()

    if action == "apply":
        result = json.loads(Path("subtitle_plan.json").read_text(encoding="utf-8"))
        if result["source"] != key or len(result["cues"]) != len(cues):
            raise ValueError("Preview again")
        win = result["selected"]
        if win not in names or not result.get("reason") or not all(len(result["scores"].get(n, [])) == 6 for n in names):
            raise ValueError("Review all candidates first")
        result["style"] = cfg[win]
        _write_ass(cues, cfg[win], result["cues"], "speech.ass", canvas=(cw, ch), y_bounds=y_bounds)
        Path("subtitle_plan.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    if action != "preview":
        raise ValueError(f"Unsupported subtitle action: {action}")

    from PIL import Image, ImageStat

    Path("preview").mkdir(exist_ok=True)
    rows: list[dict[str, Any]] = []
    frames: list[Any] = []
    default_y = y_choices[0]
    prev = default_y
    for i, (a, b, _) in enumerate(cues):
        mid = (a + b) / 2
        file = f"preview/frame{i}.png"
        _ff("-ss", mid, "-i", src, "-frames:v", 1, "-vf", f"scale={cw}:{ch}", file)
        img = Image.open(file).convert("RGB")
        frames.append(img.resize((round(cw / 4), round(ch / 4))))

        def metric(y: int) -> tuple[float, float]:
            s = ImageStat.Stat(img.crop((x_pad, max(0, y - 35), cw - x_pad, min(ch, y + 35))).convert("L"))
            return s.mean[0], s.stddev[0]

        choices = {y: metric(y) for y in y_choices}
        y = min(choices, key=lambda cand_y: choices[cand_y][1] + abs(cand_y - default_y) * 0.05 + (cand_y != prev) * 14)
        light, detail = choices[y]
        prev = y
        rows.append(
            dict(
                id=i + 1,
                time=mid,
                y=y,
                outline=3 if detail > 48 or light > 165 else 1.6,
                shadow=int(detail > 48),
                brightness=round(light),
                contrast=round(detail),
            )
        )

    for j in range(0, len(frames), 15):
        _sheet(frames[j : j + 15], 5, f"preview/subjects{j // 15}.png")
    count = min(8, len(rows))
    ids = sorted(round(i * (len(rows) - 1) / max(count - 1, 1)) for i in range(count))
    samples: list[Any] = []
    for k, name in enumerate(names):
        path = f"preview/style{k}.ass"
        _write_ass(cues, cfg[name], rows, path, canvas=(cw, ch), y_bounds=y_bounds)
        for i in ids:
            file = f"preview/{k}-{i + 1}.png"
            _ff("-i", f"preview/frame{i}.png", "-vf", f"settb=1/1000,setpts=PTS+{rows[i]['time']}/TB,ass={path}", "-frames:v", 1, file)
            samples.append(Image.open(file).resize((round(cw / 2), round(ch / 2))))
    _sheet([samples[k * count + i] for i in range(count) for k in range(3)], 3, "preview/compare.png")
    Path("subtitle_plan.json").write_text(
        json.dumps(
            dict(
                source=key,
                canvas=[cw, ch],
                candidates=names,
                sample_ids=[i + 1 for i in ids],
                selected=names[0],
                reason="",
                scores={},
                cues=rows,
            ),
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
