"""Public Adapter Tier façade for upper application orchestration.

Upper layers (`application/*`) import ONLY from `viral_video.adapters`, never
reaching directly into `adapters.providers.*` or `adapters.models.*`.
"""
from viral_video.adapters.router import (
    catalog,
    collect_remote,
    discover_models,
    execute_service,
    invoke_external,
    narration_defaults,
    prepare,
    prepare_voices,
    render_video,
    resolve,
    review_clip,
    service,
    validate_review,
    worker_timeout,
)

__all__ = [
    "catalog",
    "collect_remote",
    "discover_models",
    "execute_service",
    "invoke_external",
    "narration_defaults",
    "prepare",
    "prepare_voices",
    "render_video",
    "resolve",
    "review_clip",
    "service",
    "validate_review",
    "worker_timeout",
]
