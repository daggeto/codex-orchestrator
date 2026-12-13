"""Single-level provider fallbacks for graph workflow agents.

An agent profile sets its own fallback: ``None`` picks the built-in default
(the other provider), ``{"enabled": False}`` turns it off, and a
``{"provider", "model", "effort"}`` object chooses one. A graph node inherits
the profile's fallback when it has no ``fallback`` key, overrides it with an
object, or turns it off with ``null``.
"""

import hashlib
import json
import re
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from orchestrator.roles.loader import RoleConfig

# "hit your (5-hour |weekly )?limit" covers Claude's plan limits; "at capacity"
# is a provider overload that another provider can absorb.
LIMIT_PATTERNS = re.compile(
    r"usage limit|rate[ _-]?limit|\b429\b|quota|hit your (?:[\w-]+ )?limit|limit reached|too many requests"
    r"|insufficient (credits|quota)|out of credits|at capacity",
    re.I,
)

# How long a limited backend is skipped when the message names no reset time.
DEFAULT_COOLDOWN_SECONDS = 60 * 60
MAX_COOLDOWN_SECONDS = 24 * 60 * 60
RESET_TIME = re.compile(
    r"(?:resets|try again at)\s+(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)(?:\s*\(([\w/+-]+)\))?", re.I)

# backend -> monotonic deadline. In memory only: a restart clears it, and the
# next limit error sets it again.
_cooldowns: dict[str, float] = {}

DEFAULT_FALLBACK = {
    "claude": {"provider": "codex", "model": "gpt-6.1-sol"},
    "codex": {"provider": "claude", "model": "claude-opus-5-5"},
}

# Marks a graph node without a ``fallback`` key: it uses its profile's fallback.
INHERIT = "agent"


def is_limit_error(*texts: str) -> bool:
    return any(LIMIT_PATTERNS.search(text) for text in texts if text)


def limit_reset_seconds(text: str, now: datetime | None = None) -> int:
    """Seconds until the reset time a limit message names, or the default.

    Understands "resets 1:20pm (Europe/Vilnius)" and "try again at 2:39 PM".
    A time without a zone is read as local time.
    """
    match = RESET_TIME.search(text or "")
    if not match:
        return DEFAULT_COOLDOWN_SECONDS
    hour, minute = int(match.group(1)) % 12, int(match.group(2) or 0)
    if match.group(3).lower().startswith("p"):
        hour += 12
    zone = None
    if match.group(4):
        try:
            zone = ZoneInfo(match.group(4))
        except (ZoneInfoNotFoundError, ValueError):
            zone = None
    current = (now or datetime.now(timezone.utc)).astimezone(zone)
    reset = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if reset <= current:
        reset += timedelta(days=1)
    return min(int((reset - current).total_seconds()) + 60, MAX_COOLDOWN_SECONDS)


def mark_limited(backend: str, message: str = "") -> None:
    """Skip ``backend`` in new graph steps until its limit resets."""
    _cooldowns[backend] = time.monotonic() + limit_reset_seconds(message)


def is_cooling(backend: str) -> bool:
    deadline = _cooldowns.get(backend)
    if deadline is None:
        return False
    if time.monotonic() >= deadline:
        _cooldowns.pop(backend, None)
        return False
    return True


def fallback_role(base: RoleConfig, fb: dict) -> RoleConfig:
    options = {}
    if fb["provider"] != base.backend:
        options = dict(
            provider_options={}, claude_flags=[], mcp_config=None, features={},
            config_overrides={k: v for k, v in base.config_overrides.items()
                              if k not in {"model", "model_reasoning_effort"}},
        )
    digest = hashlib.sha256(json.dumps(
        [fb["provider"], fb.get("model"), fb.get("effort")]).encode()).hexdigest()[:8]
    return replace(base, name=f"{base.name}--fallback-{digest}", backend=fb["provider"],
                   model=fb.get("model") or None, fallback={"enabled": False},
                   effort=fb.get("effort") or base.reasoning_effort, **options)


def default_fallback(role: RoleConfig) -> dict | None:
    default = DEFAULT_FALLBACK.get(role.backend)
    return {**default, "effort": role.reasoning_effort or "medium"} if default else None


def profile_fallback(role: RoleConfig) -> dict | None:
    """The fallback a profile uses when a node does not override it."""
    fb = role.fallback
    if fb is None:
        return default_fallback(role)
    if fb.get("enabled") is False:
        return None
    return {"provider": fb["provider"], "model": fb.get("model"),
            "effort": fb.get("effort") or role.reasoning_effort}


def node_fallback(node_value: Any, role: RoleConfig) -> dict | None:
    """Resolve a graph node's effective fallback against its profile."""
    if node_value == INHERIT:
        return profile_fallback(role)
    return node_value if isinstance(node_value, dict) else None


def check_fallback(base: RoleConfig, fb: Any, get_provider) -> None:
    """Raise ValueError when ``fb`` is not a usable fallback for ``base``."""
    if not isinstance(fb, dict):
        raise ValueError("fallback must be an object")
    if not isinstance(fb.get("provider"), str) or not fb["provider"]:
        raise ValueError("choose a fallback provider")
    if not isinstance(fb.get("model"), str) or not fb["model"]:
        raise ValueError("choose a fallback model")
    if fb.get("effort") is not None and not isinstance(fb["effort"], str):
        raise ValueError("effort must be a string or null")
    role = fallback_role(base, fb)
    get_provider(role.backend).validate(role)
    if role.backend == base.backend and role.configured_model == base.configured_model:
        raise ValueError("fallback must use a different provider or model")
