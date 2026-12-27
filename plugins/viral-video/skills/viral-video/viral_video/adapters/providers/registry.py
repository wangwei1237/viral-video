"""Provider registry and local readiness prober (Sub-tier 3.2 trunk)."""
from __future__ import annotations

import os

from viral_video.adapters.models.catalog import ModelProfile
from viral_video.adapters.providers import base
from viral_video.adapters.providers.agent import AgentProvider
from viral_video.adapters.providers.bailian import BailianProvider
from viral_video.adapters.providers.base import ProviderTransport
from viral_video.adapters.providers.command import CommandProvider
from viral_video.adapters.providers.minimax import MinimaxProvider
from viral_video.adapters.providers.openai import OpenAIProvider
from viral_video.adapters.providers.volc_ark import VolcArkProvider

_PROVIDERS: dict[str, ProviderTransport] = {
    "bailian": BailianProvider(),
    "volc_ark": VolcArkProvider(),
    "minimax": MinimaxProvider(),
    "openai": OpenAIProvider(),
    "command": CommandProvider(),
    "agent": AgentProvider(),
}


def get_provider(provider_id: str) -> ProviderTransport:
    if provider_id not in _PROVIDERS:
        raise ValueError(f"Unknown provider: {provider_id}")
    return _PROVIDERS[provider_id]


def command_provider() -> CommandProvider:
    prov = _PROVIDERS["command"]
    assert isinstance(prov, CommandProvider)
    return prov


def probe_missing(profile: ModelProfile) -> list[str]:
    tools = [*profile.tools, *profile.command[:1]]
    missing = [t for t in tools if not base.has_cli_binary(t)]
    if profile.keys and not any(os.getenv(k) for k in profile.keys):
        missing.append("|".join(profile.keys))
    return missing


def discover_vendor_models(
    *,
    provider: str | None = None,
    modality: str | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    vendors = ("bailian", "volc_ark", "minimax", "openai")
    targets = (provider,) if provider in vendors else vendors
    results: dict[str, Any] = {}
    for vid in targets:
        prov = _PROVIDERS[vid]
        discover_fn = getattr(prov, "discover_models", None)
        if callable(discover_fn):
            results[vid] = discover_fn(modality=modality, limit=limit)
    return results
