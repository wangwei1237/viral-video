"""Offline photo-motion regression: real encoding, deliberate jitter and sequence review."""
import json
import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, os.getenv("TEST_VIRAL_DIR", str(Path(__file__).resolve().parents[1] / "plugins/viral-video/skills/viral-video")))
from viral_video.media.kenburns import MOTIONS, camera_path, render_kenburns, run_kenburns
from viral_video.probing.motion import inspect_motion
from viral_video.quality.inspection import photo_sequence_warnings


def main(root):
    plan = dict(primary="drama", secondary=[], duration=3, resolution="180P",
                dialogue=False, narration=False, subtitles=False, production_mode="drama")
    config = root / "plan.json"
    config.write_text(json.dumps(plan))
    photo = root / "photo.png"
    layer = root / "layer.png"
    output = root / "out.mp4"
    im = Image.new("RGB", (360, 640), "navy")
    pen = ImageDraw.Draw(im)
    for i in range(0, 640, 23):
        pen.line((0, i, 360, i+37), "gold", 5)
        pen.line((i, 0, i-81, 640), "white", 4)
    im.save(photo)
    fg = Image.new("RGBA", im.size)
    ImageDraw.Draw(fg).ellipse((100, 180, 260, 340), fill="red")
    fg.save(layer)
    for motion in MOTIONS:
        result = render_kenburns(plan, photo, output, duration=1, motion=motion, anchor=(.4, .35))
        report = result["motion_quality"]
        assert report["passed"] and report["tracked_pairs"] == 29, result
        if motion == "static":
            assert not report["warnings"]

    path = list(camera_path("zoom-in", 90, (180, 320), (225, 400), (.3, .4)))
    assert all(abs(54*a+c-67.5) < 1e-6 and abs(128*e+f-160) < 1e-6 for a,_,c,_,e,f in path)
    assert path[0][2] < path[1][2] < 1
    episode = root / "episode-001"
    episode.mkdir()
    args = [str(config), str(photo), str(output), "--duration", "1", "--foreground", str(layer),
            "--anchor", ".4", ".35", "--register-shot", "S01-001", "--episode-dir", str(episode)]
    info = run_kenburns(args)
    assert info["registered"]["motion_info"]["motion_quality"]["passed"]
    baseline = output.read_bytes()
    with patch("viral_video.media.kenburns.inspect_motion", return_value={"passed": False}):
        try:
            run_kenburns(args)
        except ValueError as exc:
            assert "jitter" in str(exc)
        else:
            raise AssertionError("failed motion registered")
    assert output.read_bytes() == baseline

    # Oscillate by one pixel on alternate frames. No intended camera motion.
    bad = root / "bad.mp4"
    sp.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(photo), "-frames:v", "30",
            "-vf", "format=rgb24,crop=180:320:x='90+mod(n,2)':y=100", "-pix_fmt", "yuv420p", str(bad)], check=True)
    report = inspect_motion(bad, (180, 320), [(1,0,0,0,1,0)]*30)
    assert not report["passed"] and report["residual_reversals"] > 10, report
    rows = [dict(id=s, method="local", duration=4) for s in ("a", "b")]
    registry = {r["id"]: [dict(method="photo-zoom-in", motion_info={"motion_quality": {"warnings": []}})] for r in rows}
    notes = photo_sequence_warnings(rows, registry)
    assert len(notes) == 2, notes
    rows.insert(1, dict(id="cut", method="video", duration=1))
    assert not photo_sequence_warnings(rows, registry)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        main(Path(tmp))
    print("PASS: camera paths, subpixel rendering, layers, jitter gate, registration and sequence warnings")
