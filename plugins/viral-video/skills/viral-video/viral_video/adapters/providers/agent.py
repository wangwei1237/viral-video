"""Host agent delegation provider (`review`, `continuity`, `text`, `search`)."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from viral_video.adapters.models.catalog import ModelProfile


class AgentProvider:
    provider_id = "agent"

    def render_video(self, profile: ModelProfile, **kwargs: Any) -> dict[str, Any]:
        raise ValueError("AgentProvider cannot synthesize video clips directly")

    def collect_video(self, profile: ModelProfile, task_id: str, out_path: Path, details: dict[str, Any]) -> None:
        raise ValueError("AgentProvider has no remote video tasks")

    def invoke_service(
        self,
        profile: ModelProfile,
        stage: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {"delegate": "agent", "request": dict(payload)}
