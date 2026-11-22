"""Provider lookup. Third-party packages register through the
``orchestrator.providers`` entry point group (value: a ``Provider`` subclass)."""

from __future__ import annotations

import logging
from importlib.metadata import entry_points

from orchestrator.providers.base import Provider

logger = logging.getLogger(__name__)

PROVIDERS: dict[str, Provider] = {}
_loaded = False


def register_provider(provider: Provider) -> None:
    if not provider.id:
        raise ValueError("Provider id is required")
    PROVIDERS[provider.id] = provider


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    from orchestrator.providers.claude import ClaudeProvider
    from orchestrator.providers.codex import CodexProvider
    register_provider(CodexProvider())
    register_provider(ClaudeProvider())
    for ep in entry_points(group="orchestrator.providers"):
        try:
            register_provider(ep.load()())
        except Exception:
            logger.exception("Failed to load provider entry point %s", ep.name)


def get_provider(provider_id: str) -> Provider:
    _load()
    try:
        return PROVIDERS[provider_id]
    except KeyError:
        raise ValueError(f"Unknown provider: {provider_id}. Available: {sorted(PROVIDERS)}") from None


def all_providers() -> list[Provider]:
    _load()
    return list(PROVIDERS.values())
