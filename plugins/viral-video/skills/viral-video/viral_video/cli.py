"""Tier-0 public CLI root: parses top-level invocation, binds ProductionContext, and delegates to application."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent))

from viral_video.application.orchestrator import dispatch
from viral_video.core.context import bind
from viral_video.core.env import load_pwd_dotenv


def main(name: str, command: str, *args: str) -> int:
    load_pwd_dotenv()
    ctx = bind(name, "preview" if command == "preview" else "production")
    return dispatch(ctx, command, list(args))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("viral PROJECT COMMAND [args]")
    try:
        sys.exit(main(*sys.argv[1:]))
    except (KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
