"""Single-level provider fallbacks, and pauses when every provider is limited.

An agent profile sets its own fallback: ``None`` picks the built-in default
(the other provider), ``{"enabled": False}`` turns it off, and a
``{"provider", "model", "effort"}`` object chooses one. A graph node inherits
the profile's fallback when it has no ``fallback`` key, overrides it with an
object, or turns it off with ``null``. Built-in steps use their profile's
fallback through ``send_with_fallback``.

When the primary and its fallback are both limited, or the fallback is off, the
step returns ``limit_pause``: the run pauses with a ``resume_at`` time instead of
failing, and the service resumes it then (``recovery.resume_limited_runs``).
"""

import hashlib
import json
import logging
import re
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from orchestrator.roles.loader import RoleConfig

logger = logging.getLogger(__name__)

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

# backend -> wall-clock deadline (epoch seconds). Saved in the meta table so a
# restart still knows which provider is limited and until when.
_cooldowns: dict[str, float] = {}
COOLDOWN_KEY = "backend_cooldowns"

# Run phase while every usable provider is limited; the run resumes at resume_at.
USAGE_LIMIT_PAUSE = "waiting_for_usage_limit"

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
    A time without a zone is read as local time. When the text names several
    reset times, such as a primary and a fallback error, the latest one counts.
    """
    current_utc = now or datetime.now(timezone.utc)
    waits = []
    for match in RESET_TIME.finditer(text or ""):
        hour, minute = int(match.group(1)) % 12, int(match.group(2) or 0)
        if match.group(3).lower().startswith("p"):
            hour += 12
        zone = None
        if match.group(4):
            try:
                zone = ZoneInfo(match.group(4))
            except (ZoneInfoNotFoundError, ValueError):
                zone = None
        current = current_utc.astimezone(zone)
        reset = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if reset <= current:
            reset += timedelta(days=1)
        waits.append(min(int((reset - current).total_seconds()) + 60, MAX_COOLDOWN_SECONDS))
    return max(waits) if waits else DEFAULT_COOLDOWN_SECONDS


def mark_limited(backend: str, message: str = "") -> float:
    """Skip ``backend`` in new steps until its limit resets. Returns the deadline."""
    _cooldowns[backend] = max(_cooldowns.get(backend, 0.0), time.time() + limit_reset_seconds(message))
    return _cooldowns[backend]


def is_cooling(backend: str) -> bool:
    deadline = _cooldowns.get(backend)
    if deadline is None:
        return False
    if time.time() >= deadline:
        _cooldowns.pop(backend, None)
        return False
    return True


async def load_cooldowns(store) -> None:
    """Restore saved cooldowns at startup, dropping those that already ended."""
    row = await store.one("SELECT value FROM meta WHERE key=?", (COOLDOWN_KEY,))
    try:
        saved = json.loads(row["value"]) if row else {}
    except ValueError:
        saved = {}
    current = time.time()
    _cooldowns.update({backend: float(deadline) for backend, deadline in saved.items()
                       if isinstance(deadline, (int, float)) and deadline > current})


async def save_cooldowns(store) -> None:
    current = time.time()
    live = {backend: deadline for backend, deadline in _cooldowns.items() if deadline > current}
    await store.write("INSERT OR REPLACE INTO meta VALUES (?, ?)", (COOLDOWN_KEY, json.dumps(live)))


async def record_limit(ctx, backend: str, message: str) -> None:
    """Remember a limited backend for this run and, durably, for new steps."""
    limited = ctx.variables.setdefault("_limited_backends", [])
    if backend not in limited:
        limited.append(backend)
    mark_limited(backend, message)
    try:
        await save_cooldowns(ctx.store)
    except Exception:
        logger.exception("Could not save the %s cooldown", backend)


def limit_pause(step_id: str, error: str, output: dict | None = None, backends=()):
    """A step result that pauses the run until the limit resets, instead of failing it.

    It resumes when the last of ``backends`` (or the time ``error`` names) resets.
    The run checkpoint stays at ``step_id``. ``_limited_backends`` is cleared so
    the resumed step tries its primary provider again."""
    from orchestrator.workflows.steps import StepResult
    deadline = max([time.time() + limit_reset_seconds(error)] + [_cooldowns[b] for b in backends if b in _cooldowns])
    resume = datetime.fromtimestamp(deadline, timezone.utc)
    pause = {"step": step_id, "resume_at": resume.isoformat(), "reason": error}
    logger.warning("Step %s paused until %s: %s", step_id, pause["resume_at"], error)
    return StepResult(True, output={**(output or {}), "_usage_pause": pause, "_limited_backends": []},
                      pause_reason=USAGE_LIMIT_PAUSE)


def resume_label(resume_at: str | None) -> str:
    """Local time a paused run resumes, such as "1:20 PM" or "Dec 16, 1:20 PM"."""
    try:
        when = datetime.fromisoformat(str(resume_at)).astimezone()
    except ValueError:
        return "the provider limit resets"
    clock = when.strftime("%I:%M %p").lstrip("0")
    return clock if when.date() == datetime.now().astimezone().date() else when.strftime("%b %d, ") + clock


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


async def fallback_agent(ctx, primary, fb: dict):
    """The running agent for ``primary``'s fallback role, started on first use."""
    role = fallback_role(primary.role, fb)
    agent = ctx.get_agent_for_role(role.name)
    if agent:
        return agent
    agent = await ctx.registry.create_agent(role, task_id=ctx.variables.get("task_id"))
    await ctx.registry.start_agent(agent.agent_id)
    return agent


def primary_limited(ctx, backend: str) -> bool:
    return backend in (ctx.variables.get("_limited_backends") or []) or is_cooling(backend)


async def switch_to_fallback(ctx, step_id: str, primary, fb: dict, error: str):
    """Record the primary's limit and return the fallback agent for the rest of the step."""
    await record_limit(ctx, primary.role.backend, error)
    agent = await fallback_agent(ctx, primary, fb)
    switch = {"step": step_id, "from": f"{primary.role.backend}/{primary.role.configured_model}",
              "to": f"{agent.role.backend}/{agent.role.configured_model}", "error": error}
    ctx.variables.setdefault("_fallbacks", []).append(switch)
    logger.warning("Step %s switching from %s to %s: %s", step_id, switch["from"], switch["to"], error)
    return agent


async def send_with_fallback(ctx, step_id: str, primary, thread_key: str, message, *, cwd=None,
                             fresh: bool = False, model: str | None = None, fallback: Any = INHERIT):
    """Send one built-in step turn, moving to the profile's fallback on a limit error.

    Returns ``(turn, agent, error)``. ``error`` is set only when every usable
    provider hit its limit; the caller then returns ``limit_pause``."""
    fb = node_fallback(fallback, primary.role)
    agent, using = primary, False
    if fb and primary_limited(ctx, primary.role.backend):
        agent, using = await fallback_agent(ctx, primary, fb), True
    while True:
        key = f"{thread_key}:fallback" if using else thread_key
        thread = await ctx.acquire_thread(agent, key, cwd=cwd, model=None if using else model, fresh=fresh)
        await ctx.persist_step_thread(agent, thread)
        turn = (await agent.send_message(thread, message, model=model) if model and not using
                else await agent.send_message(thread, message))
        if turn.ok or not is_limit_error(turn.error or "", turn.full_text):
            return turn, agent, None
        error = turn.error or turn.full_text
        if fb and not using:
            agent, using = await switch_to_fallback(ctx, step_id, primary, fb, error), True
            continue
        await record_limit(ctx, agent.role.backend, error)
        return turn, agent, (f"{agent.role.backend} limit: {error}")


def usable_role(role: RoleConfig) -> RoleConfig:
    """``role``, or its fallback while the role's provider is cooling down."""
    fb = profile_fallback(role)
    return fallback_role(role, fb) if fb and is_cooling(role.backend) else role
