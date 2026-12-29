"""Offline integration tests exercising the sole public CLI root `scripts/viral` and real FFmpeg pipeline."""
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

V = Path(os.environ.get("TEST_VIRAL_DIR", Path(__file__).resolve().parents[1] / "plugins/viral-video/skills/viral-video"))
sys.path.insert(0, str(V))

from viral_video.domain.plan import video_spec
from viral_video.domain.style import resolve
from viral_video.quality.asset_check import _load_shots
from viral_video.storage.registry import manifest, read, register, sha, write


def call(*args, fail=False):
    r = sp.run(list(map(str, args)), capture_output=True, text=True, timeout=45)
    assert bool(r.returncode) == fail, (args, r.stdout, r.stderr)
    return r.stderr if fail else r.stdout


def main(root: Path):
    os.chdir(root)
    ep = root / "projects/p/episode-001"
    src = ep / "scenes/scene-01.json"
    plan = ep.parent / "creative_plan.json"
    data = dict(
        duration=6,
        primary="cinematic",
        secondary=[],
        dialogue=False,
        narration=False,
        subtitles=False,
        production_mode="drama",
        allow_empty_assets=True,
        allow_empty_assets_reason="Abstract fixture",
    )
    write(plan, data)
    for ratio, size in [("9:16", (720, 1280)), ("16:9", (1280, 720)), ("1:1", (720, 720))]:
        spec = video_spec(dict(data, ratio=ratio))
        assert (spec["width"], spec["height"]) == size

    one, two = "S01-001", "S01-002"
    write(
        src,
        dict(
            scene={"id": "S01", "name": "Sky", "description": "Colorful sky"},
            shots=[
                dict(id=x, scene="S01", duration=3, kind="t2v", prompt="Light waves", use_prev_last_frame_as_first=False)
                for x in (one, two)
            ],
        ),
    )
    src.with_suffix(".md").write_text("# Light", encoding="utf-8")

    stub = root / "stub.py"
    stub.write_text(
        """import json,sys
from pathlib import Path
payload=json.load(sys.stdin)
with Path('submissions').open('a') as f: print(payload['request']['out_path'],file=f)
sys.exit(1)
""",
        encoding="utf-8",
    )
    config = root / "providers.json"
    write(config, dict(defaults=dict(video="mock", review="agent"), adapters=dict(mock=dict(command=[sys.executable, str(stub)], capabilities=["video"]))))
    os.environ.update(VIRAL_SKILL_DIR="/missing", VIRAL_PROVIDERS_FILE=str(config), VIRAL_PROJECTS_DIR=str(root / "projects"))

    def cli(*args, **kw):
        return call(V / "scripts/viral", "p", *args, **kw)

    from gates import advance

    def ready(target="render"):
        advance(cli, ep, plan, target)

    cli("compile")
    assert "reused" in cli("compile")
    compiled = ep / "storyboard.json"
    x = read(compiled)
    x["shots"][0]["prompt"] = "edited"
    write(compiled, x)
    assert _load_shots(ep, "render")[0]["prompt"] == "edited"
    assert "Stale" in cli("render", "--dry-run", fail=True)
    cli("compile")

    sources = root / "media_sources.json"
    write(sources, {"sourcing_decisions": [1], "verified_facts": [2]})
    manifest(sources, dict(local_path="x"))
    assert read(sources)["sourcing_decisions"] == [1] and read(sources)["verified_facts"] == [2]
    sources.write_text("{", encoding="utf-8")
    try:
        manifest(sources, dict(local_path="y"))
    except ValueError:
        pass
    else:
        raise AssertionError("Broken JSON silently reset")
    assert sources.read_text(encoding="utf-8") == "{"

    call("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=180x320:r=30:d=3", "in.mp4")
    call("ffmpeg", "-v", "error", "-i", "in.mp4", "-frames:v", "1", "photo.png")
    call("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=420:duration=1", "tone.wav")

    state = ep / "shots_state.json"
    write(state, {one: dict(attempts=[dict(version=3)], winner_version=3)})
    original = sha(state)

    cli("media", "video", "in.mp4", "out.mp4", "--mode", "clip", "--plan", plan, "--register-shot", one, "--episode-dir", ep)
    assert json.loads(cli("render", "--dry-run"))["targets"] == [two]
    assert json.loads(cli("render", "--dry-run"))["needs_animatic"]
    assert "Unconfirmed" in cli("render", fail=True)
    assert not read(ep / "production_state.json").get("submissions")

    panels = ep / "storyboard-panels"
    panels.mkdir(exist_ok=True)
    shutil.copyfile("photo.png", panels / (two + ".png"))
    cli("storyboard", "animatic")
    cli("storyboard", "animatic", "--confirm")

    scene = read(src)
    scene["shots"][1]["use_prev_last_frame_as_first"] = True
    write(src, scene)
    cli("compile")
    assert "Split chain" in cli("render", "--dry-run", fail=True)
    scene["shots"][1]["use_prev_last_frame_as_first"] = False
    write(src, scene)
    cli("compile")

    assert "unreviewed" in cli("stitch", fail=True)
    assert "Invalid" in cli("review", "../bad", 1, 9, "sample", fail=True)
    cli("review", one, 1, 9, "fixture")
    assert sha(state) == original
    assert "Local shot" in cli("render", "--shot", one, fail=True)

    ready("storyboard")
    ticket = json.loads(cli("finish", "storyboard", src))
    assert ticket["status"] == "PENDING" and "camera" in ticket["criteria"]
    evidence = {k: "Checked fixture " + k for k in ticket["criteria"] if k != "camera"}
    write(ep / "missing-camera.json", dict(id=ticket["id"], verdict="PASS", evidence=evidence))
    assert "evidence" in cli("assess", "storyboard", ep / "missing-camera.json", fail=True)
    ready()
    assert json.loads(cli("render", "--failed-only"))["targets"] == []
    assert "plan-id" in cli("render", fail=True)
    assert "external review" in cli("estimate", "--with-review", fail=True)
    pid = json.loads(cli("estimate"))["plan_id"]
    cli("render", "--plan-id", pid, fail=True)
    assert "Reconcile" in cli("render", fail=True)
    cli("resolve-task", two, "confirmed failed")
    cli("render", "--failed-only", "--plan-id", pid, fail=True)
    pid2 = json.loads(cli("estimate", "--failed-only"))["plan_id"]
    assert pid2 != pid
    cli("render", "--failed-only", "--plan-id", pid2, fail=True)
    cli("resolve-task", two, "confirmed failed")
    assert "budget" in cli("render", "--shot", two, "--retry", fail=True)
    assert len(Path("submissions").read_text(encoding="utf-8").splitlines()) == 2
    assert one not in Path("submissions").read_text(encoding="utf-8")
    assert read(state)[one]["winner_version"] == 3
    original = sha(state)

    cli("motion", plan, "photo.png", "motion.mp4", "--duration", "3", "--register-shot", two, "--episode-dir", ep)
    cli("review", two, 1, 8, "fixture")
    write(ep / "audio_plan.json", dict(voices={one: "tone.wav"}, bgm="tone.wav", effects=[dict(file="tone.wav", time=1)]))
    ready("editing")
    cli("stitch")
    cli("gate", "check", "render")
    cli("viewer", "--no-open")
    assert "viral-clips" in (ep / "viewer.html").read_text(encoding="utf-8")

    master = ep / "final/viral-master.mp4"
    cli("deliver", plan, master)
    assert sha("final.mp4") == sha("final_clean.mp4") and sha(state) == original
    assert read(master.with_suffix(".shots.json"))[0]["voice_sha256"] == sha("tone.wav")

    for primary in "drama cinematic documentary educational commercial atmospheric".split():
        assert resolve(dict(data, primary=primary))["primary"] == primary

    for style, renderer in [("custom", "ass"), ("y2k-tv-commercial", "html")]:
        folder = root / style
        folder.mkdir()
        os.chdir(folder)
        write(Path("plan.json"), dict(data, style_id=style, primary="commercial", dialogue=True, subtitles=True))
        Path("speech.srt").write_text(
            "1\n00:00:00,200 --> 00:00:01,600\n闪亮登场\n\n2\n00:00:03,300 --> 00:00:04,900\n全新体验\n",
            encoding="utf-8",
        )
        cli("timeline", "plan.json", master)
        cli("timeline", "plan.json", master, "--sync")
        assert [x["shot"] for x in read(Path("timeline.json"))["segments"]] == [one, two]
        assert read(Path("resolved_style.json"))["subtitle"]["renderer"] == renderer
        if renderer == "html":
            assert len(read(Path("y2k_cues.json"))) == 2
        if renderer == "ass":
            cli("subtitles", "plan.json", master, "preview")
            report = Path("subtitle_plan.json")
            sub = read(report)
            sub.update(scores={n: [8] * 6 for n in sub["candidates"]}, reason="automated rendering fixture")
            write(report, sub)
        previous = os.environ.get("PATH", "")
        try:
            if renderer == "html":
                shim = folder / "bin"
                shim.mkdir()
                (shim / "node").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
                (shim / "node").chmod(0o755)
                os.environ["PATH"] = str(shim) + ":" + previous
            deliver_out = json.loads(cli("deliver", "plan.json", master))
        finally:
            os.environ["PATH"] = previous
        exported = read(Path("render_report.json"))
        assert deliver_out == exported
        assert exported["matching_frames"] and exported["identical_audio"]
        assert exported["renderer"] == ("ass" if renderer == "ass" else "pillow-simplified")
        assert exported["requested_renderer"] == renderer
        assert exported["fallback"] is (renderer != "ass")
        if renderer == "html":
            assert exported.get("fallback_reason")
        os.chdir(root)

    # Verify untracked accepted AI winner adoption alongside reviewed local clip
    clip = ep / "clips" / (two + ".mp4")
    clip.parent.mkdir(exist_ok=True)
    shutil.copyfile("in.mp4", clip)
    native = read(state)
    native[two] = dict(attempts=[dict(version=1, status="SUCCEEDED", review=dict(verdict="ACCEPT"))], winner_version=1, winner_path=str(clip))
    write(state, native)
    original = sha(state)
    (ep.parent / "production.db").unlink()
    (ep / "production_state.json").unlink()
    write(ep / "production_plan.json", dict(routes={one: "real_video", two: "video"}))
    cli("compile")
    cli("review", one, 1, 9, "re-verified local clip")
    assert "UNTRACKED" in cli("status")
    cli("adopt", two, "Verified matching input and winner")
    ready("editing")
    cli("stitch", "--out", "hybrid.mp4")
    assert [r["method"] for r in read(Path("hybrid.shots.json"))] == ["real_video", "video"]
    assert sha(state) == original

    revised = read(src)
    revised["shots"][0].update(duration=10, prompt="Train")
    write(src, revised)
    cli("compile")
    assert json.loads(cli("status"))["shots"][0]["status"] == "STALE"
    cli("stitch", fail=True)
    shutil.copyfile("out.mp4", clip)
    assert "STALE" in cli("status")
    cli("stitch", fail=True)

    assert register(ep, one, Path("out.mp4"), "x", "test")["version"] == 1
    assert register(ep, one, Path("motion.mp4"), "y", "test")["version"] == 2
    assert "Stale" in cli("review", one, 1, 8, "old", fail=True)
    with ProcessPoolExecutor(3) as pool:
        tasks = [pool.submit(register, ep, "extra-" + str(i), Path("out.mp4"), "src", "test") for i in range(6)]
        for t in tasks:
            t.result()
    assert len(read(ep / "shot_registry.json")) == 8

    state.write_text("{", encoding="utf-8")
    cli("status", fail=True)
    assert state.read_text(encoding="utf-8") == "{"
    print("PASS: compile, stale guard, asset records, review, retries, budget, routing, audio, export, six modes, subtitles, Y2K, hybrid, concurrency, corruption")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        main(Path(d))
