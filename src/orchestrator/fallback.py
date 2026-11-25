"""Single-level provider fallbacks for graph workflow agents."""

import re
from dataclasses import replace

from orchestrator.roles.loader import RoleConfig

LIMIT_PATTERNS = re.compile(
    r"usage limit|rate[ _-]?limit|\b429\b|quota|hit your limit|limit reached|too many requests|insufficient (credits|quota)|out of credits",
    re.I,
)

DEFAULT_FALLBACK = {
    "claude": {"provider": "codex", "model": "gpt-6.1-sol"},
    "codex": {"provider": "claude", "model": "claude-opus-5-5"},
}


def is_limit_error(*texts: str) -> bool:
    return any(LIMIT_PATTERNS.search(text) for text in texts if text)


def fallback_role(base: RoleConfig, fb: dict) -> RoleConfig:
    options = {}
    if fb["provider"] != base.backend:
        options = dict(
            provider_options={}, claude_flags=[], mcp_config=None, features={},
            config_overrides={k: v for k, v in base.config_overrides.items()
                              if k not in {"model", "model_reasoning_effort"}},
        )
    return replace(base, name=f"{base.name}--fallback", backend=fb["provider"],
                   model=fb.get("model") or None,
                   effort=fb.get("effort") or base.reasoning_effort, **options)


def default_fallback(role: RoleConfig) -> dict | None:
    default = DEFAULT_FALLBACK.get(role.backend)
    return {**default, "effort": role.reasoning_effort or "medium"} if default else None
