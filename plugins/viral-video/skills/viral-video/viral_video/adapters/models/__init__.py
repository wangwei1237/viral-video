"""Pure declarative model profile registry (Sub-tier 3.3 leaf)."""
from viral_video.adapters.models.catalog import (
    ALIASES,
    BUILTIN_MODELS,
    ModelProfile,
    all_profiles,
    effective_model_id,
    fingerprint_dict,
    narration_options,
    normalize_identifier,
    parse_external_profiles,
    public_descriptor,
    stage_default,
)

__all__ = [
    "ALIASES",
    "BUILTIN_MODELS",
    "ModelProfile",
    "all_profiles",
    "effective_model_id",
    "fingerprint_dict",
    "narration_options",
    "normalize_identifier",
    "parse_external_profiles",
    "public_descriptor",
    "stage_default",
]
