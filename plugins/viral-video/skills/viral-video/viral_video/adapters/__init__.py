"""Public Adapter Tier façade for upper application orchestration.

Upper layers (`application/*`) import ONLY from `viral_video.adapters`, never
reaching directly into `adapters.providers.*` or `adapters.models.*`.
"""
from viral_video.adapters.router import (
    catalog,
    collect_remote,
    describe_stage_route,
    discover_models,
    effective_routes,
    execute_service,
    invoke_external,
    narration_defaults,
    prepare,
    prepare_review,
    prepare_voices,
    render_video,
    resolve,
    resolve_video_target,
    resolve_with_model,
    review_clip,
    routing_summary,
    service,
    service_spec,
    summarize_costs,
    validate_review,
    worker_timeout,
)

__all__ = [
    "catalog",
    "collect_remote",
    "describe_stage_route",
    "discover_models",
    "effective_routes",
    "execute_service",
    "invoke_external",
    "narration_defaults",
    "prepare",
    "prepare_review",
    "prepare_voices",
    "render_video",
    "resolve",
    "resolve_video_target",
    "resolve_with_model",
    "review_clip",
    "routing_summary",
    "service",
    "service_spec",
    "summarize_costs",
    "validate_review",
    "worker_timeout",
]
