"""Read-only usage audit of workflows and agent profiles.

Usage comes from ``tasks.settings_json`` (the workflow a task ran) and
``agents.role`` (each agent the service started). References come from the
stored workflow definitions and a text search of the source tree for the quoted
name. The signal column is a hint for a person deciding what to retire; the
audit never changes anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any

ACTIVE_DAYS = 14
# Workflows the service starts on its own, so task counts understate their use.
SERVICE_WORKFLOWS = {
    "feedback-analysis": "Feedback Loop analysis",
    "feedback": "Feedback approval",
    "scope-options": "scope recovery",
    "pr-completion": "publication",
    "design-system": "Design system page",
}
_FALLBACK_SUFFIX = re.compile(r"--fallback-[0-9a-f]+$")
_SOURCE_DIRS = ("src/orchestrator", "web/src")
_SOURCE_SUFFIXES = {".py", ".ts", ".tsx"}
# Seed modules define every built-in by name, so they say nothing about use.
_SEED_FILES = {"src/orchestrator/workflows/builtins.py", "src/orchestrator/workflow_audit.py"}


@dataclass
class AuditRow:
    name: str
    count: int = 0
    last_used: str | None = None
    defined: bool = True
    used_by: list[str] = field(default_factory=list)
    code_refs: list[str] = field(default_factory=list)
    signal: str = ""


def profiles_in(value: Any, found: set[str]) -> set[str]:
    """Collect every profile or role name a stored graph definition mentions."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("profile", "role") and isinstance(item, str) and item:
                found.add(item)
            elif key == "role_overrides" and isinstance(item, dict):
                found.update(item)
            profiles_in(item, found)
    elif isinstance(value, list):
        for item in value:
            profiles_in(item, found)
    return found


def _code_refs(root: Path, names: set[str]) -> dict[str, list[str]]:
    """Map each name to the non-test source files that contain it as a quoted string."""
    refs: dict[str, list[str]] = {name: [] for name in names}
    patterns = {name: re.compile(rf"[\"']{re.escape(name)}[\"']") for name in names}
    for base in _SOURCE_DIRS:
        for path in sorted((root / base).rglob("*")):
            if path.suffix not in _SOURCE_SUFFIXES or ".test." in path.name or "node_modules" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            if rel in _SEED_FILES:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            for name, pattern in patterns.items():
                if pattern.search(text):
                    refs[name].append(rel)
    return refs


def _signal(row: AuditRow, today: datetime, service: str | None = None, *, gone="gone (history only)") -> str:
    if not row.defined:
        return gone
    if service:
        return f"keep: started by {service}"
    if not row.last_used:
        return "never used" if not row.used_by else "never used directly"
    days = (today - datetime.fromisoformat(row.last_used)).days
    return "active" if days <= ACTIVE_DAYS else f"idle {days} days"


async def audit(store, root: Path, *, today: datetime | None = None) -> dict[str, list[AuditRow]]:
    today = today or datetime.now(timezone.utc)
    defs = await store.rows("SELECT name, definition_json FROM workflow_defs WHERE deleted_at IS NULL")
    tasks = await store.rows(
        "SELECT json_extract(settings_json,'$.workflow') AS name, count(*) AS n, max(created_at) AS last "
        "FROM tasks WHERE json_extract(settings_json,'$.workflow') IS NOT NULL GROUP BY name")
    agents = await store.rows("SELECT role, count(*) AS n, max(created_at) AS last FROM agents GROUP BY role")
    profiles = await store.rows("SELECT name FROM agent_profiles WHERE deleted_at IS NULL")

    workflows = {r["name"]: AuditRow(r["name"]) for r in defs}
    for r in tasks:
        row = workflows.setdefault(r["name"], AuditRow(r["name"], defined=False))
        row.count, row.last_used = r["n"], r["last"]

    agent_rows = {r["name"]: AuditRow(r["name"]) for r in profiles}
    for r in agents:
        name = _FALLBACK_SUFFIX.sub("", r["role"])
        row = agent_rows.setdefault(name, AuditRow(name, defined=False))
        row.count += r["n"]
        row.last_used = max(filter(None, (row.last_used, r["last"])))
    for r in defs:
        for profile in sorted(profiles_in(r["definition"], set())):
            if profile in agent_rows:
                agent_rows[profile].used_by.append(r["name"])

    refs = _code_refs(root, set(workflows) | set(agent_rows))
    for row in workflows.values():
        row.code_refs = refs[row.name]
        row.signal = _signal(row, today, SERVICE_WORKFLOWS.get(row.name) if row.defined else None)
    for row in agent_rows.values():
        row.code_refs = refs[row.name]
        row.signal = _signal(row, today, gone="internal role, no saved profile")
        if row.defined and not row.count and not row.used_by and row.code_refs:
            row.signal = "no agent runs; started from code"
    def order(row):
        return (not row.defined, -row.count, row.name)
    return {"workflows": sorted(workflows.values(), key=order),
            "profiles": sorted(agent_rows.values(), key=order)}


def format_audit(result: dict[str, list[AuditRow]]) -> str:
    def day(value):
        return value[:10] if value else "-"

    def refs(row):
        if not row.code_refs:
            return "-"
        shown = ", ".join(Path(p).name for p in row.code_refs[:3])
        return shown + (f" +{len(row.code_refs) - 3}" if len(row.code_refs) > 3 else "")

    lines = ["Workflows", f"{'Name':<24} {'Tasks':>5}  {'Last used':<10}  {'Signal':<42} Code references", "-" * 120]
    for row in result["workflows"]:
        lines.append(f"{row.name:<24} {row.count:>5}  {day(row.last_used):<10}  {row.signal:<42} {refs(row)}")
    lines += ["", "Agent profiles (runs include fallback agents)",
              f"{'Name':<24} {'Runs':>5}  {'Last used':<10}  {'Signal':<42} {'Used by workflows':<44} Code references",
              "-" * 160]
    for row in result["profiles"]:
        used_by = ", ".join(row.used_by) or "-"
        if len(used_by) > 44:
            used_by = f"{used_by[:36].rsplit(', ', 1)[0]} +{len(row.used_by) - used_by[:36].count(', ') - 1}"
        lines.append(f"{row.name:<24} {row.count:>5}  {day(row.last_used):<10}  {row.signal:<42} {used_by:<44} {refs(row)}")
    lines += ["", f"Active means used in the last {ACTIVE_DAYS} days. Code references are quoted-name matches "
              "outside tests and seed definitions. Nothing is changed."]
    return "\n".join(lines)
