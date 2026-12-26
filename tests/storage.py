"""Multi-episode SQLite ledger isolation, path binding, relocation portability, and concurrent writes."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(os.getenv("TEST_VIRAL_DIR", Path(__file__).resolve().parents[1] / "plugins/viral-video/skills/viral-video"))
sys.path.insert(0, str(V))

from viral_video.storage import database as storage, ledger

with tempfile.TemporaryDirectory() as d:
    base = Path(d).resolve()
    project = base / "projects/fixture"
    episodes = [project / f"episode-{i:03}" for i in range(1, 5)]
    for ep in episodes:
        ep.mkdir(parents=True)

    def exercise(ep: Path) -> None:
        file = ep / "production_state.json"
        for n in range(4):
            ledger.commit(file, dict(jobs={"S01": dict(note=ep.name)}, submissions=[dict(seconds=n)]))
        ledger.save_artifacts(ep / "shot_registry.json", {"S01": [dict(path=str(ep / "v.mp4"))]})
        assert ledger.restore(file)["jobs"]["S01"]["note"] == ep.name

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(exercise, episodes))

    assert len(list(project.rglob("production.db"))) == 1
    with ledger.connect(episodes[0]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone() == (4,)
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert str(project) not in str(conn.execute("SELECT body FROM artifacts").fetchall())

    moved = project.rename(base / "moved")
    storage.relocate(moved, project)
    for ep in episodes:
        new = moved / ep.name
        assert ledger.artifacts(new / "shot_registry.json")["S01"][0]["path"] == str(new / "v.mp4")

    env = dict(os.environ)
    env.pop("VIRAL_PROJECTS_DIR", None)

    def command(cwd: Path, *args: str):
        return subprocess.run([V / "scripts/viral", "moved", *args], cwd=cwd, capture_output=True, env=env)

    (moved / "creative_plan.json").write_text("{}", encoding="utf-8")
    assert json.loads(command(new, "paths").stdout)["database"] == str(moved / "production.db")
    assert command(V, "resume").returncode != 0

    bad = base / "bad/episode-001"
    bad.mkdir(parents=True)
    (bad.parent / "production.db").write_bytes(b"broken")
    try:
        ledger.events(bad)
    except (sqlite3.DatabaseError, ValueError):
        pass
    else:
        raise AssertionError("Corrupt root database accepted")
    assert (bad.parent / "production.db").read_bytes() == b"broken"

print("PASS multi-episode isolation, concurrency, @project encoding, relocation, skill write guard and corruption guard")
