"""Run independent shot chains concurrently via isolated worker child processes."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from viral_video import adapters
from viral_video.core.settings import SKILL_ROOT
from viral_video.storage import ledger

WORKER = SKILL_ROOT / "viral_video/application/worker.py"


def _dispatch(ep: Path, task: str, p: dict[str, Any], frame: str | None) -> str | None:
    env = dict(
        os.environ,
        VIRAL_TASK=task,
        VIRAL_SHOT=p["id"],
        VIRAL_SERVICES=json.dumps({"review": p["review"]}),
        VIRAL_PROJECT_FALLBACKS=json.dumps({"review": p["review"]}),
        VIRAL_USER_OVERRIDES=json.dumps({"review": {"target": p["review"], "source": "frozen_plan"}}),
    )
    if frame:
        env["VIRAL_FIRST_FRAME"] = frame
    else:
        env.pop("VIRAL_FIRST_FRAME", None)
    subprocess.run(
        [sys.executable, "-B", str(WORKER)],
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=adapters.worker_timeout(p["provider"]),
    )
    last = ledger.attempt(ep, p["id"], task)
    if not last or (last.get("review") or {}).get("verdict") in ("REJECT", "ERROR"):
        return None
    return last.get("last_frame_path")


def execute(ep: Path, tasks: dict[str, str], concurrency: int) -> list[str]:
    groups: list[list[tuple[str, dict[str, Any]]]] = []
    for _, task in tasks.items():
        p = ledger.task(ep, task)[0]
        if not p["predecessor"]:
            groups.append([])
        elif not groups or groups[-1][-1][1]["id"] != p["predecessor"]:
            raise ValueError("Invalid chain")
        groups[-1].append((task, p))

    def run_chain(group: list[tuple[str, dict[str, Any]]]) -> None:
        frame: str | None = None
        for task, p in group:
            if p["predecessor"] and (not frame or not Path(frame).is_file()):
                break
            try:
                frame = _dispatch(ep, task, p, frame)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print(p["id"], type(exc).__name__, file=sys.stderr)
                break

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        list(pool.map(run_chain, groups))
    return [sid for sid, task in tasks.items() if ledger.task(ep, task)[1] == "RESERVED"]
