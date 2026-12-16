"""Lanes: trim an existing graph workflow for one task.

A task may carry the run variable ``lanes``::

    {"ui": true | false | None, "mode": "standard" | "quick",
     "reason": "...", "decided_by": "person" | "agent"}

Graph nodes opt in with ``run_if``:

- ``ui``: runs only when the task has UI work. When ``ui`` is unset the node runs
  while the task has no commits yet (planning), and afterwards only when the
  task diff touches UI files, as UX reviews and screenshots always did.
- ``standard``: runs only in standard mode; quick mode skips it.

A skipped node records a done (or approved) result with the reason, so the run
continues along the node's usual route. Code review, approvals and QA checks can
never carry ``run_if`` (``graph.validate_graph``).
"""
from __future__ import annotations

from typing import Any

LANES = "lanes"
RUN_CONDITIONS = ("ui", "standard")
MODES = ("standard", "quick")
DECIDERS = ("person", "agent")
SKIPS = "_lane_skips"

# Seeded graphs and the nodes each one may skip.
_FEATURE = {"ux": "ui", "ux-review": "ui", "capture": "ui", "architect-consult": "standard"}
LANE_NODES: dict[str, dict[str, str]] = {
    "feature": _FEATURE,
    "feature-designed": _FEATURE,
    "feature-lite": {"ux": "ui", "capture": "ui"},
    "feedback": {"ux-advisor": "ui", "capture": "ui"},
}


def normalize(value: Any) -> dict[str, Any] | None:
    """A validated lanes value, or None when absent. Raises ValueError when malformed."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("lanes must be an object")
    unknown = set(value) - {"ui", "mode", "reason", "decided_by"}
    if unknown:
        raise ValueError("unknown lanes fields: " + ", ".join(sorted(unknown)))
    ui = value.get("ui")
    if ui is not None and not isinstance(ui, bool):
        raise ValueError("lanes.ui must be true, false or null")
    mode = value.get("mode") or "standard"
    if mode not in MODES:
        raise ValueError("lanes.mode must be one of " + ", ".join(MODES))
    reason = value.get("reason") or ""
    if not isinstance(reason, str) or len(reason) > 2000:
        raise ValueError("lanes.reason must be a string of at most 2000 characters")
    decided_by = value.get("decided_by") or "person"
    if decided_by not in DECIDERS:
        raise ValueError("lanes.decided_by must be person or agent")
    return {"ui": ui, "mode": mode, "reason": reason.strip(), "decided_by": decided_by}


def merge(current: Any, update: Any) -> dict[str, Any] | None:
    """Apply ``update`` over ``current``. An agent never overrides a person's decision."""
    current, update = normalize(current), normalize(update)
    if update is None:
        return current
    if current and current["decided_by"] == "person" and update["decided_by"] == "agent":
        return current
    return update


def from_routing(routing: dict[str, Any]) -> dict[str, Any]:
    """Lanes from an approved feedback routing (``feedback.validate_routing``)."""
    ui = routing.get("ux_mode") != "none"
    return {"ui": ui, "mode": "standard", "reason": routing.get("rationale", "")[:2000], "decided_by": "person"}


def _because(lanes: dict[str, Any], default: str) -> str:
    reason = (lanes.get("reason") or "").strip()
    return f"{default} ({reason})" if reason else default


def planned_skip(condition: str | None, variables: dict[str, Any]) -> str | None:
    """Why the task's lanes rule this node out, or None when they do not (yet)."""
    try:
        lanes = normalize(variables.get(LANES))
    except ValueError:
        return None
    if not condition or not lanes:
        return None
    if condition == "ui" and lanes["ui"] is False:
        return _because(lanes, "the task has no UI work")
    if condition == "standard" and lanes["mode"] == "quick":
        return _because(lanes, "the task runs in quick mode")
    return None


async def skip_reason(condition: str | None, variables: dict[str, Any]) -> str | None:
    """Why this node is skipped now, or None when it runs."""
    planned = planned_skip(condition, variables)
    if planned or condition != "ui":
        return planned
    try:
        ui = (normalize(variables.get(LANES)) or {}).get("ui")
    except ValueError:
        ui = None
    if ui is not None:
        return None
    from orchestrator.workflows.capture import UI_FILE, changed_files
    files = await changed_files(variables.get("task_worktree") or variables.get("cwd"), variables.get("task_baseline"))
    if not files or any(UI_FILE.search(name) for name in files):
        return None
    return "the change touches no UI files"


def skipped_lines(nodes: list[dict[str, Any]], variables: dict[str, Any]) -> list[str]:
    """One line per node the lanes rule out, plus nodes already skipped in this run."""
    lines, seen = [], set()
    for skip in variables.get(SKIPS) or []:
        if skip.get("step") not in seen:
            seen.add(skip.get("step"))
            lines.append(f"- {skip.get('label') or skip.get('step')}: {skip.get('reason')}")
    for node in nodes:
        reason = planned_skip(node.get("run_if"), variables)
        if reason and node["id"] not in seen:
            seen.add(node["id"])
            lines.append(f"- {node.get('label') or node['id']}: {reason}")
    return lines


def apply_conditions(name: str, data: dict[str, Any]) -> bool:
    """Set the seeded ``run_if`` conditions on a graph definition. Returns whether it changed.

    A node that already has a condition, or was removed, is left alone."""
    changed = False
    for node in data.get("nodes") or []:
        condition = LANE_NODES.get(name, {}).get(node.get("id"))
        if condition and not node.get("run_if") and node.get("kind") in {"agent", "capture"}:
            node["run_if"] = condition
            changed = True
    return changed


def adopt(name: str, data: dict[str, Any]) -> bool:
    return apply_conditions(name, data)
