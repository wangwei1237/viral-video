"""Isolated concurrent render worker: consumes one immutable reserved task under hard process timeout."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from viral_video import adapters
from viral_video.core.context import current
from viral_video.ports.contracts import bind_task_recorder
from viral_video.probing.media import probe_video
from viral_video.storage import ledger
from viral_video.storage.registry import lock, sha, write


def _extract_last_frame(video_path: Path, frame_path: Path) -> bool:
    frame_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-sseof", "-1", "-i", str(video_path), "-update", "1", "-q:v", "2", str(frame_path)],
            capture_output=True,
            timeout=60,
            check=True,
        )
        return frame_path.exists()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as e:
        print(f"warn: extract_last_frame failed: {e}", file=sys.stderr)
        return False


def main() -> None:
    bind_task_recorder(ledger.record_task)
    ep = current().episode
    task = os.environ["VIRAL_TASK"]
    p, phase, _, _ = ledger.task(ep, task)
    sid = p["id"]
    name = p["provider"]
    if phase != "RESERVED" or sid != os.environ["VIRAL_SHOT"]:
        raise ValueError("Invalid reservation")
    if adapters.prepare(name, p["kind"])["adapter_revision"] != p["adapter_revision"]:
        raise ValueError("Adapter changed")
    if p.get("with_review") and p.get("review_adapter_revision"):
        if adapters.prepare_review(p["review"])["review_adapter_revision"] != p["review_adapter_revision"]:
            raise ValueError("Review adapter changed")
    if any(sha(f) != digest for f, digest in p["media_sha256"].items()):
        raise ValueError("Reference changed")
    frame = os.getenv("VIRAL_FIRST_FRAME")
    if bool(frame) != bool(p["predecessor"]):
        raise ValueError("Chain input mismatch")

    media = list(p["media"])
    voice = adapters.prepare_voices(name, ep, sid, p["entries"], p["audios"], media, sync_audio=p.get("sync_audio"))
    extra = {k: p[k] for k in ("ratio", "resolution", "seed", "negative_prompt") if p.get(k) is not None}
    extra["model"] = p["model_id"]
    if frame:
        extra["first_frame_url"] = frame

    path = ep / "shots_state.json"
    with lock(path):
        previous = ledger.artifacts(path).get(sid, {}).get("attempts", [])
        version = max([a.get("version") or 0 for a in previous] + [0]) + 1
    os.environ.update(VIRAL_ATTEMPT=str(version), VIRAL_PHASE="render")

    target = ep / "clips" / f"{sid}-ver{version}.mp4"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise ValueError("Inspect existing candidate before retry")

    params = dict(kind=p["kind"], prompt=p["prompt"], media=media, voice=voice, duration=p["duration"], out_path=target, extra=extra)
    digest = hashlib.sha256(json.dumps([params, sha(frame) if frame else None], default=str, sort_keys=True).encode("utf-8")).hexdigest()
    attempt = dict(task=task, provider=name, prompt=p["prompt"], request_digest=digest, started_at=datetime.now(timezone.utc).isoformat())

    ledger.claim(ep, task)
    try:
        result = adapters.render_video(name, **params)
        probe_video(target)
    except Exception as exc:
        ledger.publish(ep, task, sid, dict(attempt, status="FAILED", target_version=version, error=type(exc).__name__))
        raise

    last = ep / "frames" / f"{sid}-ver{version}_last.png"
    attempt.update(
        status="SUCCEEDED",
        version=version,
        model=result.get("model", p["model_id"]),
        sha256=sha(target),
        video_path=str(target),
        task_id=result.get("task_id"),
        elapsed_s=result.get("elapsed_s"),
        last_frame_path=str(last) if _extract_last_frame(target, last) else None,
        finished_at=datetime.now(timezone.utc).isoformat(),
    )
    review = dict(verdict="PENDING", score=None)
    if p.get("with_review"):
        try:
            review = adapters.review_clip(
                review_key=p["review"],
                ep_dir=ep,
                shot_id=sid,
                version=version,
                video_path=target,
                characters=p["characters"],
                prompt=p["prompt"],
                duration=p["duration"],
            )
        except Exception as exc:
            review = dict(verdict="ERROR", score=None, error=type(exc).__name__)

    attempt["review"] = review
    ledger.publish(ep, task, sid, attempt)
    write(ep / "reviews" / f"{sid}-ver{version}.json", review)
    if review["verdict"] == "ACCEPT":
        tmp = target.with_suffix(".promoting")
        shutil.copyfile(target, tmp)
        tmp.replace(ep / "clips" / (sid + ".mp4"))


if __name__ == "__main__":
    main()
