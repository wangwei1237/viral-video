"""Pure ports and request/response contracts (zero subprocesses, zero storage/adapter imports)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}

TaskEventHook = Callable[[str, str, dict[str, Any], dict[str, Any] | None], None]
MediaVerifier = Callable[[Path], None]

_task_recorder: TaskEventHook | None = None


def bind_task_recorder(hook: TaskEventHook | None) -> None:
    """Bind the application-level task event recorder (Dependency Inversion for adapters)."""
    global _task_recorder
    _task_recorder = hook


def emit_task_event(provider: str, stage: str, data: dict[str, Any], details: dict[str, Any] | None = None) -> None:
    """Emit a provider task event if a recorder is bound."""
    if _task_recorder is not None:
        _task_recorder(provider, stage, data, details)


def _stat_key(path: Path) -> tuple[int, int, int]:
    st = path.stat()
    return (st.st_mtime_ns, st.st_size, st.st_ino)


@dataclass(frozen=True)
class ServiceRequest:
    stage: str
    payload: Mapping[str, Any]

    def validate(self) -> None:
        fields = {
            "text": ["prompt"],
            "creative": ["prompt"],
            "script": ["prompt"],
            "storyboard": ["prompt"],
            "continuity": ["prompt"],
            "image": ["prompt", "directory", "name"],
            "edit": ["prompt", "directory", "name", "images"],
            "speech": ["text", "output", "voice"],
            "review": ["video_path"],
            "asr": ["input"],
            "music": ["prompt", "output"],
            "sound": ["prompt", "output"],
            "search": ["query"],
        }
        for key in fields[self.stage]:
            if not self.payload.get(key):
                raise ValueError(f"Missing {self.stage}.{key}")
        if self.stage in ("image", "edit"):
            name = self.payload["name"]
            if Path(name).name != name or name in (".", ".."):
                raise ValueError("Use a simple filename")
        if self.stage == "edit" and not isinstance(self.payload["images"], list):
            raise ValueError("Expected list of image references")

    def snapshot(self) -> dict[Path, tuple[int, int, int]] | None:
        if self.stage in ("image", "edit"):
            folder = Path(self.payload["directory"])
            if not folder.is_dir():
                return {}
            return {
                f.resolve(): _stat_key(f)
                for f in folder.iterdir()
                if f.is_file() and f.stem.startswith(self.payload["name"])
            }
        if self.stage in ("speech", "music", "sound"):
            out = Path(self.payload["output"])
            return {out.resolve(): _stat_key(out)} if out.is_file() else {}
        return None

    def verify(
        self,
        data: Any,
        before: dict[Path, tuple[int, int, int]] | None = None,
        *,
        verify_image: MediaVerifier | None = None,
        verify_audio: MediaVerifier | None = None,
    ) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("Expected JSON result")
        if self.stage in ("speech", "music", "sound"):
            out = Path(self.payload["output"]).resolve()
            if not out.is_file() or not out.stat().st_size:
                raise ValueError("No output audio")
            if before is not None and out in before and _stat_key(out) == before[out]:
                raise ValueError("Stale output audio was not produced by this call")
            if verify_audio is not None:
                verify_audio(out)
        if self.stage in ("text", "creative", "script", "storyboard", "continuity", "asr") and not isinstance(data.get("text"), str):
            raise ValueError("Expected text result")
        if self.stage in ("image", "edit"):
            folder = Path(self.payload["directory"])
            if not folder.is_dir():
                raise ValueError("Missing generated image")
            prefix = self.payload["name"]
            candidates: list[Path] = []
            for f in sorted(folder.iterdir()):
                if not f.is_file() or not f.stat().st_size:
                    continue
                if f.suffix.lower() not in IMAGE_EXTS:
                    continue
                if not (
                    f.stem == prefix
                    or f.stem.startswith(prefix + "-")
                    or f.stem.startswith(prefix + "_")
                    or f.stem.startswith(prefix)
                ):
                    continue
                resolved = f.resolve()
                if before is not None and resolved in before and _stat_key(resolved) == before[resolved]:
                    continue
                candidates.append(resolved)
            if not candidates:
                raise ValueError("Missing newly generated image")
            if verify_image is not None:
                for img in candidates:
                    verify_image(img)
        return data


class VideoProvider(Protocol):
    def render(self, *, kind: str, prompt: str, media: list, voice: Any, duration: int, out_path: Path, extra: dict) -> dict: ...


class RemoteTask(Protocol):
    def collect(self, task_id: str, out: Path, details: dict) -> None: ...
