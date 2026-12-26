"""Vendor transport provider protocol (Sub-tier 3.2)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Protocol

from viral_video.adapters.models.catalog import ModelProfile


class ProviderTransport(Protocol):
    provider_id: str

    def render_video(
        self,
        profile: ModelProfile,
        *,
        kind: str,
        prompt: str,
        media: list[Any],
        voice: Any,
        duration: int,
        out_path: Path,
        extra: dict[str, Any],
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
