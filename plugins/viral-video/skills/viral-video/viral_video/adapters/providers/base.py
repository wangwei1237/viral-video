"""Vendor transport provider protocol and shared CLI binary locator (Sub-tier 3.2)."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Mapping, Protocol

from viral_video.adapters.models.catalog import ModelProfile

TRANSIENT_ERROR_PATTERNS = (
    "EBADF",
    "Network request failed",
    "Connection reset",
    "ConnectionError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "RemoteDisconnected",
    "Temporary failure in name resolution",
    "timed out",
    "Read timed out",
    "502 Bad Gateway",
    "503 Service Unavailable",
    "504 Gateway Time-out",
)


def is_transient_error(stderr: str) -> bool:
    return any(p in stderr for p in TRANSIENT_ERROR_PATTERNS)


def try_find_cli_binary(name: str, *, probe_login_shell: bool = False) -> str | None:
    """Locate an installed vendor CLI binary across PATH and standard npm/Homebrew/managed prefixes."""
    direct = shutil.which(name)
    if direct and os.access(direct, os.X_OK):
        return str(Path(direct).resolve())

    home = Path.home()
    viral_home = Path(os.environ.get("VIRAL_HOME", home / ".local/share/viral-video")).expanduser()
    candidates = [
        viral_home / "bin" / name,
        home / ".npm-global/bin" / name,
        *[Path(p) for p in sorted(glob.glob(str(home / f".local/share/bailian-cli/versions/*/{name}")), reverse=True)],
        home / ".local/share/arkcli-npm/volc/bin" / name,
        home / ".local/share/arkcli-npm/byteplus/bin" / name,
        home / ".local/bin/.arkcli-managed" / name,
        home / ".local/bin" / name,
        *[Path(p) for p in sorted(glob.glob(str(home / f".nvm/versions/node/*/bin/{name}")))],
        home / ".bun/bin" / name,
        home / "Library/pnpm" / name,
        Path("/opt/homebrew/bin") / name,
        Path("/usr/local/bin") / name,
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand.resolve())

    if probe_login_shell:
        shell_path = os.environ.get("SHELL") or "/bin/zsh"
        if Path(shell_path).is_file() and os.access(shell_path, os.X_OK):
            try:
                proc = subprocess.run(
                    [shell_path, "-ilc", f"command -v {name}"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                line = (proc.stdout or "").strip().splitlines()[-1] if (proc.stdout or "").strip() else ""
                if line.startswith("/") and os.access(line, os.X_OK):
                    return str(Path(line).resolve())
            except (OSError, subprocess.SubprocessError):
                pass
    return None


def has_cli_binary(name: str) -> bool:
    """Fast non-blocking check whether a CLI binary exists in PATH or standard install locations."""
    if shutil.which(name):
        return True
    # Only fall back to extra prefixes if PATH looks like a real system PATH (preserves isolated test PATHs)
    path_entries = set((os.environ.get("PATH") or "").split(os.pathsep))
    if not ({"/usr/bin", "/bin"} & path_entries):
        return False
    return try_find_cli_binary(name, probe_login_shell=False) is not None


def find_cli_binary(name: str, *, install_hint: str) -> str:
    found = try_find_cli_binary(name, probe_login_shell=True)
    if found:
        return found
    raise RuntimeError(f"Real '{name}' CLI not found in PATH. Install via: {install_hint}")


def env_with_binary_dir(binary_path: str, extra_env: Mapping[str, str] | None = None) -> dict[str, str]:
    bin_dir = str(Path(binary_path).parent)
    env = dict(os.environ)
    parts = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
    if bin_dir not in parts:
        env["PATH"] = os.pathsep.join([bin_dir, *parts])
    if extra_env:
        env.update(extra_env)
    return env


class ProviderTransport(Protocol):
    provider_id: str

    def render_video(
        self,
        profile: ModelProfile,
        *,
        kind: str,
        prompt: str,
        media: list[Any] | None = None,
        voice: Any = None,
        duration: int,
        out_path: Path,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def collect_video(
        self,
        profile: ModelProfile,
        task_id: str,
        out_path: Path,
        details: dict[str, Any],
    ) -> None: ...

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]: ...
