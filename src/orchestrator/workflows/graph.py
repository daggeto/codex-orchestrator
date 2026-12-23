"""Declarative agent graphs built in the web workflow editor.

A graph is a set of nodes (an agent profile plus instructions, or a human
question) joined by typed relations:

- ``handoff``: the target continues from the source's result.
- ``review``: the target judges the source. ``approved`` continues along the
  reviewer's own handoffs (or ends); ``changes_requested`` returns to the source.
- ``consult``: before the source works, the target advises it. The advice is
  attached to the source's context; consult nodes never route.

Every agent speaks the envelope protocol in ``orchestrator.protocol.envelope``,
so any profile, on any provider, can fill any node. ``compile_graph`` produces a
normal ``Workflow`` so checkpoints, recovery and the task UI are reused.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import uuid
from datetime import datetime, timezone
import json
import logging
import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from orchestrator.fallback import (INHERIT, check_fallback, fallback_agent, is_limit_error, limit_pause, node_fallback,
                                   primary_limited, record_limit, send_with_fallback, switch_to_fallback)
from orchestrator.providers import get_provider
from orchestrator.protocol.envelope import (
    STATUSES, EnvelopeError, parse_envelope, render_inbound, repair_prompt)
from orchestrator.workflows.plan_approval import PLAN_SUMMARY_KEY, PLAN_SUMMARY_FORMAT, append_revision, discussion_turn
from orchestrator.workflows.engine import Workflow
from orchestrator.workflows.small_change import REVISION_CHURN_MARKER
from orchestrator.workflows.steps import Step, StepResult, checkout_instructions, task_snapshot

logger = logging.getLogger(__name__)

USAGE_KEYS = ("input_tokens", "output_tokens", "cached_tokens", "total_tokens", "duration_ms")


def usage_entry(step_id: str, label: str, agent, turns: list[dict]) -> dict | None:
    """One step's token use and cost, summed over its turns, for ``_usage``.

    Claude reports its real cost; Codex reports tokens only, so its cost is an
    estimate from the audit rate table and marked as such.
    """
    if not turns:
        return None
    from datetime import datetime, timezone
    from orchestrator.audit import estimate_cost
    entry: dict[str, Any] = {"step": step_id, "label": label, "backend": agent.role.backend,
                             "model": agent.role.model, "turns": len(turns)}
    for key in USAGE_KEYS:
        entry[key] = sum(int(turn.get(key) or 0) for turn in turns)
    reported = [turn["cost_usd"] for turn in turns if turn.get("cost_usd") is not None]
    if len(reported) == len(turns):
        entry["cost_usd"] = round(sum(reported), 6)
    else:
        entry["cost_usd"] = estimate_cost(agent.role.model, entry["input_tokens"], entry["output_tokens"], entry["cached_tokens"])
        entry["cost_estimated"] = True
    entry["at"] = datetime.now(timezone.utc).isoformat()
    return entry


SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
RELATIONS = ("handoff", "review", "consult")
KINDS = ("agent", "human", "design", "capture")
DESIGN_STATUSES = ["done", "blocked"]
REVIEWER_STATUSES = ["approved", "changes_requested", "blocked", "needs_input"]
WORKER_STATUSES = ["done", "blocked", "needs_input"]
HUMAN_REVIEW_STATUSES = ["approved", "changes_requested"]
APPROVALS = {"approve", "approved", "lgtm", "ok", "okay", "yes", "y", "ship it", "looks good"}
SUCCESS = ("done", "approved")
MAX_REPAIRS = 2
MAX_QUESTION_ROUNDS = 3
# Nodes whose first "blocked" gets one environment-preparation turn from the node
# their failures go back to (the implementer), before the person is asked.
ENVIRONMENT_PREP_NODES = {"checks"}
MAX_ENVIRONMENT_PREPS = 1
ENVIRONMENT_PREP = (
    'The automated checks for this task are blocked by the environment. QA reported:\n{summary}\n{details}\n\n'
    'Prepare this checkout\'s test environment so the checks can run. Install declared dependencies with '
    'repository setup commands and existing lockfiles into checkout-local ignored directories, and make tool '
    'paths resolve to this checkout. Do not edit source, run tests, typecheck, lint or builds, change global '
    'configuration, or touch live services. Report the exact setup commands, the absolute tool paths and '
    'command environment QA should use, and any blocker you could not resolve, such as missing credentials.'
)
STOP_ANSWERS = {"stop", "cancel", "end", "abort"}
CONTINUE_ANSWERS = {"retry", "continue"}
# Requested-changes results a reviewer may return before the person is asked: the first
# sends the work back for one fix, the second (the fix did not settle it) asks. Then how
# many times in a row the same blocking findings may come back.
DEFAULT_REVIEW_ROUNDS = 2
SAME_FINDINGS_LIMIT = 3


def _finding_text(f) -> str:
    """Readable text for a finding, whether a Finding dataclass, a dict or a plain string."""
    if isinstance(f, dict):
        return str(f.get("text") or f.get("summary") or f)
    return str(getattr(f, "text", None) or f)


def blocked_fingerprint(node_id: str, summary: str, head: str | None) -> str:
    """Identity of a blocked result: same node, same reason, same commit.

    Numbers, hashes and paths are dropped from the reason, as in validation
    failure signatures, so a timestamp or temp path does not make it look new."""
    text = re.sub(r"(/[^\s]+)+", "<path>", (summary or "").lower())
    text = re.sub(r"\b[0-9a-f]{7,}\b|\d+", "#", text)
    text = " ".join(text.split())[:500]
    return hashlib.sha256(json.dumps([node_id, text, head or ""]).encode()).hexdigest()[:16]


def findings_fingerprint(findings: list, summary: str) -> str:
    """Identity of a set of blocking findings, ignoring order, numbers, hashes and paths."""
    texts = [str(f.get("text") or f.get("summary") or f) if isinstance(f, dict) else str(f) for f in findings or []]
    norm = sorted(" ".join(re.sub(r"\b[0-9a-f]{7,}\b|\d+", "#", re.sub(r"(/[^\s]+)+", "<path>", t.lower())).split())
                  for t in (texts or [summary or ""]))
    return hashlib.sha256(json.dumps(norm).encode()).hexdigest()[:16]


def review_rounds(graph: "GraphDef", node: "Node") -> int | None:
    """Round limit for a reviewer node, the lowest of its review edges. None when it reviews nothing."""
    limits = [e.max_rounds or DEFAULT_REVIEW_ROUNDS for e in graph.edges if e.relation == "review" and e.target == node.id]
    return min(limits) if limits else None


def skippable_review(graph: "GraphDef", node: "Node", profiles: dict[str, Any]) -> bool:
    """Whether a small diff may skip this node: an agent that reviews a writing agent's changes.

    A node that judges screenshots always runs, and so does one marked always_review."""
    if node.kind != "agent" or node.always_review or "approved" not in statuses(graph, node):
        return False
    if any(graph.node(nid).kind == "capture" for nid in inputs(graph, node.id)):
        return False
    for edge in graph.edges:
        author = graph.node(edge.source) if edge.relation == "review" and edge.target == node.id else None
        if author and author.kind == "agent":
            profile = profiles.get(author.profile)
            sandbox = profile.get("sandbox") if isinstance(profile, dict) else getattr(profile, "sandbox", None)
            if sandbox and sandbox != "read-only":
                return True
    return False


# Run-state key naming the human node currently waiting, and the phase a run
# keeps when the service stops during that wait.
WAITING_FOR_HUMAN = "waiting_for_human"
WAITING_FOR_HUMAN_PHASE = "waiting_for_human_input"
_TEMPLATE = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


def _builtin(name: str) -> str | None:
    """Template values every graph can use without a workflow variable."""
    if name == "design_system_tool":
        from orchestrator.design_system_tools import tool_command
        return tool_command()
    return None


class GraphError(ValueError):
    def __init__(self, errors: list[dict[str, str]]):
        self.errors = errors
        super().__init__("; ".join(f"{e['path']}: {e['message']}" for e in errors))


@dataclass
class Node:
    id: str
    label: str = ""
    kind: str = "agent"
    profile: str | None = None
    # INHERIT (no key) uses the profile's fallback, None turns it off, a dict overrides it.
    fallback: dict[str, Any] | str | None = INHERIT
    instructions: str = ""
    allowed_statuses: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    position: dict[str, float] = field(default_factory=dict)
    # Per-node reasoning effort; None uses the profile's effort.
    effort: str | None = None
    # Start a new conversation on every visit instead of resuming the node's thread.
    fresh_thread: bool = False
    # Human nodes: a run condition that approves this node on its own ("approved_brief").
    skippable_if: str | None = None
    # Agent and capture nodes: a lane condition this node needs ("ui" or "standard", workflows/lanes.py).
    run_if: str | None = None
    # Reviewer nodes: review even a small, low-risk change (workflows/review_skip.py).
    always_review: bool = False
    step: str | None = None
    config: dict = field(default_factory=dict)


@dataclass
class Edge:
    source: str
    target: str
    relation: str = "handoff"
    condition: str = "*"  # a status, or * for any successful status
    note: str = ""
    id: str = ""
    # Review edges only: requested-changes rounds before the person is asked. None uses the default.
    max_rounds: int | None = None


@dataclass
class GraphDef:
    name: str
    description: str = ""
    entry: str = ""
    max_iterations: int = 40
    prepare_worktree: bool = True
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    settings: dict = field(default_factory=dict)

    def node(self, node_id: str) -> Node | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            **({"settings": self.settings} if self.settings else {}),
            "name": self.name, "description": self.description, "entry": self.entry,
            "max_iterations": self.max_iterations, "prepare_worktree": self.prepare_worktree,
            "nodes": [{k: v for k, v in vars(n).items()
                       if not (k in {"step", "config"} and n.kind != "step")
                       and not (k == "fallback" and v == INHERIT)
                       and not (k == "effort" and v is None) and not (k in {"fresh_thread", "always_review"} and v is False)
                       and not (k in {"skippable_if", "run_if"} and v is None)}
                      for n in self.nodes],
            "edges": [{"id": e.id, "from": e.source, "to": e.target, "relation": e.relation,
                       "condition": e.condition, "note": e.note,
                       **({"max_rounds": e.max_rounds} if e.max_rounds is not None else {})} for e in self.edges],
        }


def _str_list(value, path, errors) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        errors.append({"path": path, "message": "must be a list of strings"})
        return []
    return value


def parse_graph(data: Any) -> tuple[GraphDef | None, list[dict[str, str]]]:
    """Structural parse. Semantic checks happen in ``validate_graph``."""
    errors: list[dict[str, str]] = []
    if not isinstance(data, dict):
        return None, [{"path": "", "message": "definition must be an object"}]
    nodes = []
    for i, raw in enumerate(data.get("nodes") or []):
        path = f"nodes[{i}]"
        if not isinstance(raw, dict):
            errors.append({"path": path, "message": "must be an object"})
            continue
        if raw.get("fallback") is not None and not isinstance(raw["fallback"], dict):
            errors.append({"path": f"{path}.fallback", "message": "must be an object or null"})
        position = raw.get("position") if isinstance(raw.get("position"), dict) else {}
        if raw.get("effort") is not None and not isinstance(raw["effort"], str):
            errors.append({"path": f"{path}.effort", "message": "must be a string or null"})
        if raw.get("skippable_if") is not None and not isinstance(raw["skippable_if"], str):
            errors.append({"path": f"{path}.skippable_if", "message": "must be a string or null"})
        if raw.get("run_if") is not None and not isinstance(raw["run_if"], str):
            errors.append({"path": f"{path}.run_if", "message": "must be a string or null"})
        if raw.get("fresh_thread") is not None and not isinstance(raw["fresh_thread"], bool):
            errors.append({"path": f"{path}.fresh_thread", "message": "must be true or false"})
        if raw.get("always_review") is not None and not isinstance(raw["always_review"], bool):
            errors.append({"path": f"{path}.always_review", "message": "must be true or false"})
        if raw.get("kind") == "step" and not isinstance(raw.get("config"), dict):
            errors.append({"path": f"{path}.config", "message": "must be an object"})
        nodes.append(Node(
            id=str(raw.get("id") or ""), label=str(raw.get("label") or ""),
            kind=str(raw.get("kind") or "agent"), profile=raw.get("profile") or None,
            fallback=(raw["fallback"] if isinstance(raw["fallback"], dict) else None) if "fallback" in raw else INHERIT,
            instructions=str(raw.get("instructions") or ""),
            allowed_statuses=_str_list(raw.get("allowed_statuses"), f"{path}.allowed_statuses", errors),
            outputs=_str_list(raw.get("outputs"), f"{path}.outputs", errors),
            position={k: float(v) for k, v in position.items() if k in ("x", "y") and isinstance(v, (int, float))},
            effort=raw["effort"] if isinstance(raw.get("effort"), str) and raw["effort"] else None,
            fresh_thread=raw.get("fresh_thread") is True,
            skippable_if=raw["skippable_if"] if isinstance(raw.get("skippable_if"), str) and raw["skippable_if"] else None,
            run_if=raw["run_if"] if isinstance(raw.get("run_if"), str) and raw["run_if"] else None,
            always_review=raw.get("always_review") is True,
            step=raw.get("step"), config=raw.get("config") if isinstance(raw.get("config"), dict) else {},
        ))
    edges = []
    for i, raw in enumerate(data.get("edges") or []):
        if not isinstance(raw, dict):
            errors.append({"path": f"edges[{i}]", "message": "must be an object"})
            continue
        rounds = raw.get("max_rounds")
        if rounds is not None and (type(rounds) is not int or not 1 <= rounds <= 20):
            errors.append({"path": f"edges[{i}].max_rounds", "message": "must be an integer from 1 to 20"})
            rounds = None
        edges.append(Edge(
            source=str(raw.get("from") or raw.get("source") or ""),
            target=str(raw.get("to") or raw.get("target") or ""),
            relation=str(raw.get("relation") or "handoff"),
            condition=str(raw.get("condition") or "*"), note=str(raw.get("note") or ""),
            id=str(raw.get("id") or f"e{i}"), max_rounds=rounds,
        ))
    iterations = data.get("max_iterations", 40)
    if type(iterations) is not int or not 1 <= iterations <= 500:
        errors.append({"path": "max_iterations", "message": "must be an integer from 1 to 500"})
        iterations = 40
    if "settings" in data and not isinstance(data["settings"], dict):
        errors.append({"path": "settings", "message": "must be an object"})
    graph = GraphDef(
        name=str(data.get("name") or ""), description=str(data.get("description") or ""),
        entry=str(data.get("entry") or (nodes[0].id if nodes else "")),
        max_iterations=iterations, prepare_worktree=data.get("prepare_worktree", True) is not False,
        nodes=nodes, edges=edges, settings=data.get("settings") if isinstance(data.get("settings"), dict) else {},
    )
    return graph, errors


def statuses(graph: GraphDef, node: Node) -> list[str]:
    if node.allowed_statuses:
        return list(dict.fromkeys(node.allowed_statuses))
    reviews = any(e.relation == "review" and e.target == node.id for e in graph.edges)
    if node.kind == "human":
        return list(HUMAN_REVIEW_STATUSES) if reviews else ["done"]
    if node.kind == "design":
        return list(DESIGN_STATUSES)
    if node.kind == "capture":
        from orchestrator.workflows.capture import CAPTURE_STATUSES
        return list(CAPTURE_STATUSES)
    if reviews:
        return list(REVIEWER_STATUSES)
    return list(WORKER_STATUSES)


def routes(graph: GraphDef, node: Node) -> dict[str, str]:
    """Map each status this node can return to the next node id."""
    allowed = statuses(graph, node)
    table: dict[str, str] = {}
    outgoing = [e for e in graph.edges if e.source == node.id and e.relation != "consult"]
    # Explicit status edges win, then review returns, then "any success" edges.
    for edge in outgoing:
        if edge.condition != "*":
            table.setdefault(edge.condition, edge.target)
    for edge in graph.edges:
        if edge.relation == "review" and edge.target == node.id:
            table.setdefault("changes_requested", edge.source)
    for edge in outgoing:
        if edge.condition == "*":
            for status in allowed:
                if status in SUCCESS:
                    table.setdefault(status, edge.target)
    return table


def success_loop(graph: GraphDef) -> list[str] | None:
    """A cycle that follows only done/approved routes, as node ids with the first repeated at the end.

    Such a run never ends even when every step succeeds, and no round limit stops it:
    max_rounds only counts changes_requested returns. A reversed review edge
    (reviewer -> author) is the usual cause."""
    following = {node.id: sorted({target for status, target in routes(graph, node).items()
                                  if status in SUCCESS and graph.node(target)}) for node in graph.nodes}
    state: dict[str, int] = {}

    def visit(nid: str, path: list[str]) -> list[str] | None:
        state[nid] = 1
        path.append(nid)
        for target in following.get(nid, []):
            if state.get(target) == 1:
                return path[path.index(target):] + [target]
            if not state.get(target):
                found = visit(target, path)
                if found:
                    return found
        state[nid] = 2
        path.pop()
        return None

    for node in graph.nodes:
        if not state.get(node.id):
            found = visit(node.id, [])
            if found:
                return found
    return None


def repairer(graph: GraphDef, node: Node) -> str | None:
    """Profile of the agent node this node's requested changes go to, if any."""
    target = routes(graph, node).get("changes_requested")
    found = graph.node(target) if target else None
    return found.profile if found and found.kind == "agent" else None


def consults(graph: GraphDef, node_id: str) -> list[str]:
    return [e.target for e in graph.edges if e.relation == "consult" and e.source == node_id]


def inputs(graph: GraphDef, node_id: str, _seen: frozenset = frozenset()) -> list[str]:
    """Nodes whose results this node receives as upstream context.

    Capture nodes are transparent: a node after a capture also receives what the
    capture received, so inserting screenshots never hides the work being shown."""
    found = []
    for other in graph.nodes:
        if other.id != node_id and node_id in routes(graph, other).values():
            found.append(other.id)
            if other.kind == "capture" and other.id not in _seen:
                found += [nid for nid in inputs(graph, other.id, _seen | {other.id})
                          if nid != node_id and nid not in found]
    return found


def review_sources(graph: GraphDef) -> set[str]:
    return {nid for human in graph.nodes if human.kind == "human"
            and "changes_requested" in statuses(graph, human)
            for nid in inputs(graph, human.id) if graph.node(nid).kind == "agent"}


def relation_notes(graph: GraphDef, node_id: str) -> list[str]:
    def name(nid):
        n = graph.node(nid)
        if n and n.kind == "capture":
            return f"{n.label or n.id} (screenshots)"
        return f"{n.label or n.id} ({n.profile or ('Claude Design' if n.kind == 'design' else 'human')})" if n else nid
    notes = []
    for e in graph.edges:
        extra = f" {e.note.strip()}" if e.note.strip() else ""
        if e.source == node_id:
            if e.relation == "handoff":
                when = "when you finish" if e.condition == "*" else f"when your status is {e.condition}"
                notes.append(f"{when.capitalize()}, your result goes to {name(e.target)}.{extra}")
            elif e.relation == "review":
                notes.append(f"{name(e.target)} reviews your result. Requested changes come back to you.{extra}")
            else:
                notes.append(f"{name(e.target)} advises you before you start; their advice is in the context.{extra}")
        elif e.target == node_id:
            if e.relation == "handoff":
                notes.append(f"You continue from the result of {name(e.source)}.{extra}")
            elif e.relation == "review":
                notes.append(f"You review the result of {name(e.source)}. Return approved, or changes_requested "
                             f"with concrete findings; changes go back to {name(e.source)}.{extra}")
            else:
                notes.append(f"You advise {name(e.source)} before they work. Do not edit files.{extra}")
    return notes


def validate_graph(graph: GraphDef, profiles: dict[str, Any], reserved: set[str] = frozenset()) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    add = lambda path, message: errors.append({"path": path, "message": message})
    if not SLUG.match(graph.name):
        add("name", "use lowercase letters, digits and dashes")
    elif graph.name in reserved:
        add("name", "this name belongs to a built-in workflow")
    ids = [n.id for n in graph.nodes]
    if not graph.nodes:
        add("nodes", "add at least one agent")
    if any(n.kind == 'step' for n in graph.nodes):
        from orchestrator.workflows.step_types import STEP_TYPES, build_steps
        if graph.settings.get('format') != 1:
            add('settings.format', 'unsupported fixed workflow format')
        for i, node in enumerate(graph.nodes):
            if node.kind != 'step':
                add(f'nodes[{i}].kind', 'fixed workflows contain only fixed steps')
            if node.step not in STEP_TYPES:
                add(f'nodes[{i}].config', f"Unknown step type: {node.step}")
            if not SLUG.match(node.id) or ids.count(node.id) > 1:
                add(f'nodes[{i}].id', 'invalid or duplicate step id')
        if errors:
            return errors
        try:
            steps = build_steps(graph.nodes)
            for i, step in enumerate(steps):
                for role in Workflow(name=graph.name, steps=[step]).required_roles:
                    if role not in profiles:
                        add(f'nodes[{i}].profile', f"unknown profile '{role}'")
                options = vars(step)
                targets = [options.get(k) for k in ('next_step', 'on_approve', 'on_reject', 'on_true', 'on_false', 'first_step')]
                targets += list(getattr(step, 'consultation_routes', {}).values())
                for target in targets:
                    if target and target != '__end__' and target not in ids:
                        add(f'nodes[{i}].config', f"unknown route target '{target}'")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            add('nodes[0].config', str(exc))
        return errors
    for i, node in enumerate(graph.nodes):
        path = f"nodes[{i}]"
        if not SLUG.match(node.id):
            add(f"{path}.id", "use lowercase letters, digits and dashes")
        if ids.count(node.id) > 1:
            add(f"{path}.id", f"duplicate node id '{node.id}'")
        if node.kind not in KINDS:
            add(f"{path}.kind", f"must be one of {', '.join(KINDS)}")
        if node.skippable_if is not None:
            from orchestrator.workflows.approved_brief import SKIP_CONDITIONS
            if node.skippable_if not in SKIP_CONDITIONS:
                add(f"{path}.skippable_if", f"must be one of {', '.join(sorted(SKIP_CONDITIONS))}")
            elif node.kind != "human":
                add(f"{path}.skippable_if", "only a person's approval can be skipped")
        if node.run_if is not None:
            from orchestrator.workflows.lanes import RUN_CONDITIONS
            if node.run_if not in RUN_CONDITIONS:
                add(f"{path}.run_if", f"must be one of {', '.join(RUN_CONDITIONS)}")
            elif node.kind not in {"agent", "capture"}:
                add(f"{path}.run_if", "only agent and screenshot steps can be skipped by lanes")
            elif any(e.relation == "review" and e.target == node.id for e in graph.edges):
                add(f"{path}.run_if", "reviews and approvals always run")
            elif node.kind == "agent" and node.profile == "qa":
                add(f"{path}.run_if", "automated checks always run")
        if node.kind == "agent":
            if not node.profile:
                add(f"{path}.profile", "choose an agent profile")
            elif node.profile not in profiles:
                add(f"{path}.profile", f"unknown profile '{node.profile}'")
        if node.kind == "design" and node.profile:
            add(f"{path}.profile", "a Claude Design step runs Claude Code itself and has no agent profile")
        if node.kind == "capture" and node.profile and node.profile not in profiles:
            add(f"{path}.profile", f"unknown profile '{node.profile}'")
        if isinstance(node.fallback, dict):
            if node.kind != "agent":
                add(f"{path}.fallback", f"{node.kind} nodes cannot have a fallback")
            elif node.kind == "agent" and node.profile in profiles:
                try:
                    check_fallback(profiles[node.profile], node.fallback, get_provider)
                except (KeyError, ValueError) as exc:
                    add(f"{path}.fallback", str(exc))
        if node.effort:
            if node.kind != "agent":
                add(f"{path}.effort", "only agent nodes have a reasoning effort")
            elif node.profile in profiles:
                try:
                    levels = get_provider(profiles[node.profile].backend).capabilities.reasoning_effort_levels
                except (KeyError, ValueError):
                    levels = ()
                if levels and node.effort not in levels:
                    add(f"{path}.effort", f"must be one of {', '.join(levels)}")
        if not node.instructions.strip():
            add(f"{path}.instructions", "write instructions for this node")
        for status in node.allowed_statuses:
            if status not in STATUSES:
                add(f"{path}.allowed_statuses", f"unknown status '{status}'")
        for key in node.outputs:
            if not re.match(r"^[a-z][a-z0-9_]{0,40}$", key):
                add(f"{path}.outputs", f"output key '{key}' must be snake_case")
    if errors:
        return errors
    if graph.entry not in ids:
        add("entry", "choose the first node")
    for i, edge in enumerate(graph.edges):
        path = f"edges[{i}]"
        if edge.source not in ids or edge.target not in ids:
            add(path, "connects a node that does not exist")
            continue
        if edge.source == edge.target:
            add(path, "a node cannot connect to itself")
        if edge.relation not in RELATIONS:
            add(f"{path}.relation", f"must be one of {', '.join(RELATIONS)}")
            continue
        source, target = graph.node(edge.source), graph.node(edge.target)
        if edge.relation == "consult" and target.kind != "agent":
            add(path, "a consult target must be an agent")
        if edge.max_rounds is not None and edge.relation != "review":
            add(f"{path}.max_rounds", "only review relations have a round limit")
        if edge.relation == "handoff" and edge.condition != "*" and edge.condition not in statuses(graph, source):
            message = f"'{source.id}' never returns '{edge.condition}'"
            if (not source.allowed_statuses and source.kind in ("agent", "human")
                    and edge.condition == "done"
                    and any(e.relation == "review" and e.target == source.id for e in graph.edges)):
                message += (": it is reviewed by an incoming review edge, so it returns approved/changes_requested; "
                            "review edges go from the author to the reviewer")
            add(f"{path}.condition", message)
    if errors:
        return errors
    consult_targets = {e.target for e in graph.edges if e.relation == "consult"}
    for node in graph.nodes:
        table = routes(graph, node)
        allowed = statuses(graph, node)
        if "changes_requested" in allowed and "changes_requested" not in table:
            add(f"node {node.id}", "returns changes_requested but nothing receives the changes")
        if node.id in consult_targets:
            if table or any(e.target == node.id and e.relation != "consult" for e in graph.edges):
                add(f"node {node.id}", "an advisor (consult target) cannot also hand off, review or be reviewed")
    loop = success_loop(graph)
    if loop:
        message = ("done and approved results loop back forever: " + " → ".join(loop)
                   + ". Send work back only on changes_requested or blocked, so review rounds stay bounded")
        for edge in graph.edges:
            if edge.relation == "review" and edge.source in loop and edge.target in loop:
                message += (f". The review edge {edge.source} → {edge.target} makes '{edge.target}' the reviewer of "
                            f"'{edge.source}'; review edges go from the author to the reviewer, so if "
                            f"'{edge.source}' reviews '{edge.target}', write "
                            f'{{"from": "{edge.target}", "to": "{edge.source}", "relation": "review"}}')
                break
        add("edges", message)
    if graph.entry in consult_targets:
        add("entry", "the first node cannot be an advisor")
    # Reachability over routes; advisors are reached through their callers.
    seen, queue = {graph.entry}, deque([graph.entry])
    while queue:
        current = graph.node(queue.popleft())
        nxt = list(routes(graph, current).values()) + consults(graph, current.id)
        for target in nxt:
            if target not in seen:
                seen.add(target)
                queue.append(target)
    for node in graph.nodes:
        if node.id not in seen:
            add(f"node {node.id}", "is not reachable from the first node")
    return errors


def render_template(template: str, variables: dict[str, Any], results: dict[str, Any]) -> str:
    def lookup(match):
        path = match.group(1).split(".")
        if path[0] in results:
            value: Any = results[path[0]]
            for part in path[1:]:
                value = value.get(part) if isinstance(value, dict) else None
        elif path[0] == "task":
            value = variables.get("task_description", "")
        else:
            value = variables.get(path[0])
            if value is None:
                value = _builtin(path[0])
        if value is None:
            return match.group(0) if path[0] not in results else "(not available yet)"
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return _TEMPLATE.sub(lookup, template)


def is_approval(answer: str) -> bool:
    """A plain approval word, optionally followed by a component choices block from the approval panel."""
    from orchestrator.design_system_tools import CHOICES_HEADING
    head, _, rest = answer.strip().partition("\n")
    if rest.strip() and not rest.strip().startswith(CHOICES_HEADING):
        return False
    return head.strip().lower().rstrip(".!") in APPROVALS


def component_choice_options(upstream: list[str], results: dict[str, Any]) -> list[dict[str, Any]]:
    """Approval panel data for an upstream step that marked components "now" or "later"."""
    from orchestrator.design_system_tools import parse_component_marks
    options = []
    for nid in upstream:
        outputs = (results.get(nid) or {}).get("outputs") or {}
        components = parse_component_marks(str(outputs.get("components") or ""))
        if components:
            options.append({"type": "component_choice", "node": nid, "components": components})
    return options


def design_review_options(upstream: list[str], results: dict[str, Any], variables: dict[str, Any]) -> list[dict[str, Any]]:
    """Approval panel data for an upstream Claude Design step: screens, canvas and decisions."""
    from orchestrator.claude_design import review_option
    state = variables.get("_claude_design") or {}
    options = []
    for nid in upstream:
        folder = ((results.get(nid) or {}).get("artifacts") or {}).get("claude_design")
        if isinstance(folder, str) and folder:
            options.append({**review_option(folder, state), "node": nid})
    return options


def instruction_context(template, variables, results):
    paragraphs = re.split(r'\n\s*\n', template.strip())
    def contains_result(text):
        return any('.' in match.group(1) for match in _TEMPLATE.finditer(text))
    clean = [paragraph for paragraph in paragraphs if not contains_result(paragraph)]
    context = render_template(paragraphs[0], variables, {}) if paragraphs and not contains_result(paragraphs[0]) else ''
    return context, render_template('\n\n'.join(clean), variables, {})


def normalise_questions(result):
    questions = []
    def add(value):
        if isinstance(value, list):
            for item in value:
                add(item)
        elif isinstance(value, str):
            for item in re.split(r'(?m)^\s*(?:\d+[.)]|[-*])\s+', value):
                text = item.strip()
                if text.lower().rstrip('.') not in {'', 'none', 'n/a', 'no questions', 'no open questions'} and text not in questions:
                    questions.append(text)
    add(result.get('questions') or [])
    add((result.get('outputs') or {}).get('questions') or [])
    return [{'id': f'q{i}', 'text': text} for i, text in enumerate(questions, 1)]


def result_markdown(outputs, declared, skip=(), summary=''):
    return '\n\n'.join('## ' + key.replace('_', ' ').capitalize() + '\n\n' +
        (outputs[key] if isinstance(outputs[key], str) else json.dumps(outputs[key], indent=2))
        for key in declared if key in outputs and key not in {PLAN_SUMMARY_KEY, *skip}) or summary


def supporting_results(nodes, template, results):
    supporting = []
    for node in nodes:
        result = results.get(node['id'], {})
        outputs = result.get('outputs') or {}
        keys = re.findall(r'\{\{\s*' + re.escape(node['id']) + r'\.outputs\.([\w-]+)\s*\}\}', template)
        markdown = result_markdown(outputs, keys, summary=result.get('summary', ''))
        if markdown:
            supporting.append({**node, 'markdown': markdown})
    return supporting


def approval_summary(decision, message, state):
    blocks = [f"Approved revision {state['revision']}." if decision == 'approved' else message]
    if decision == 'approved' and message.strip():
        blocks.append(message)
    author = state['author']
    label = f"{author['label']} ({author['role']})"
    answers = [f"{i}. {q['text']}\nAnswer: {state['answers'][q['id']]}" for i, q in enumerate(state['questions'], 1) if state['answers'].get(q['id'], '').strip()]
    if answers:
        blocks.append('Answers to ' + label + ':\n' + '\n'.join(answers))
    if state['messages']:
        blocks.append('Discussion with ' + label + ':\n' + '\n'.join(
            ('You' if m['role'] == 'developer' else author['role']) + ': ' + m['text'] for m in state['messages']))
    return '\n\n'.join(blocks)


class ReviewChannel:
    def __init__(self, ctx, step_id, state, options):
        self.ctx, self.step_id, self.state, self.options = ctx, step_id, state, options
        self.queue = asyncio.Queue()
        self.request_id = None

    async def persist(self):
        self.ctx.variables.setdefault('_graph_approvals', {})[self.step_id] = self.state
        await self.ctx.persist()
        if self.request_id:
            await self.ctx.store.update_input_options(self.request_id, self.options)


class GraphNodeStep(Step):
    """Run one graph node through the envelope protocol and route on its status."""

    def __init__(self, step_id: str, *, graph: str, node: dict[str, Any], allowed: list[str],
                 table: dict[str, str], upstream: list[str], relations: list[str],
                 advisors: list[GraphNodeStep] | None = None, caller: str | None = None,
                 lane_nodes: list[dict[str, Any]] | None = None,
                 reviews: list[str] | None = None, summarize: bool = False, author=None, context_nodes=None,
                 repairer: str | None = None, max_rounds: int | None = None, reviews_changes: bool = False, **kwargs):
        super().__init__(step_id, **kwargs)
        self.graph = graph
        self.node = node
        self.role = node.get("profile")
        if node.get("kind") == "capture" and not self.role:
            from orchestrator.workflows.capture import CAPTURE_PROFILE
            self.role = CAPTURE_PROFILE
        self.allowed = allowed
        self.table = table
        self.upstream = upstream
        self.relations = relations
        self.sub_steps = advisors or []
        self.caller = caller
        # Human nodes: every node with a lane condition, to list the ones this task skips.
        self.lane_nodes = lane_nodes or []
        # Node ids whose results this node reviews; recovery uses it as the fresh-review route.
        self.reviews = reviews or []
        self.author, self.context_nodes = author, context_nodes or []
        self.summarize = summarize
        # Profile of the node this node's changes_requested goes to; it prepares the environment.
        self.repairer = repairer
        # Requested-changes rounds before the person is asked; None for nodes that review nothing.
        self.max_rounds = max_rounds
        # True when this node reviews a profile that writes to the checkout, so a small diff can skip it.
        self.reviews_changes = reviews_changes
        self.thread_key = f"graph:{step_id}"

    def _results(self, ctx) -> dict[str, Any]:
        return dict(ctx.variables.get("_graph") or {})

    def _context(self, ctx, results) -> dict[str, Any]:
        v = ctx.variables
        context: dict[str, Any] = {
            "task": v.get("task_description", ""),
            "workspace": {k: v.get(k) for k in ("cwd", "task_worktree", "task_branch", "task_baseline") if v.get(k)},
            "upstream": {nid: results[nid] for nid in self.upstream if nid in results},
        }
        if self.caller and self.caller in results:
            context["caller_last_result"] = results[self.caller]
        advice = {s.step_id: results[s.step_id] for s in self.sub_steps if s.step_id in results}
        if advice:
            context["advice"] = advice
        visits = (v.get("_graph_visits") or {}).get(self.step_id, 0)
        if visits:
            context["revision"] = visits
        guidance = (v.get("_graph_guidance") or {}).get(self.step_id)
        if guidance:
            context["developer_guidance"] = guidance
        environment = (v.get("_environment_reports") or {}).get(self.step_id)
        if environment:
            context["environment_handoff"] = environment
        return context

    def _turn(self, message, attachments=None):
        """Carry the node's reasoning effort with every turn, including repairs, and any images."""
        effort = self.node.get("effort")
        if not effort and not attachments:
            return message
        from orchestrator.agents.base import AgentInput
        return AgentInput(message, attachments=attachments, effort=effort)

    async def execute(self, ctx) -> StepResult:
        qa_checks = self.role == 'qa' and not self.caller
        if qa_checks and ctx.variables.pop('qa_permission_stop', None) is not None:
            # Continue starts a new pass. Even an early failure or interruption
            # must not revive the previous pass's diagnosis on saved recovery.
            await ctx.persist()
        for advisor in self.sub_steps:
            result = await ctx.execute_step(advisor)
            ctx.variables.update(result.output)
        results = self._results(ctx)
        if self.node.get("kind") == "human":
            return await self._human(ctx, results)
        if self.node.get("kind") == "design":
            from orchestrator.workflows.claude_design import run_design_node
            return await run_design_node(self, ctx, results)
        if self.node.get("run_if"):
            skipped = await self._skip_by_lane(ctx, results)
            if skipped:
                return skipped
        if self.reviews_changes:
            skipped = await self._skip_small_review(ctx, results)
            if skipped:
                return skipped
        if self.node.get("kind") == "capture":
            from orchestrator.workflows.capture import run_capture_node
            return await run_capture_node(self, ctx, results)
        agent = ctx.get_agent_for_role(self.role)
        if not agent:
            return StepResult(False, error=f"No running agent for profile '{self.role}'")
        primary = agent
        # A legacy graph or saved checkpoint must get the same isolation as a
        # newly seeded graph. Keep thread keys and completed checkpoint work.
        event_cursor = 0
        if qa_checks and ctx.variables.get('task_id'):
            cursor = await ctx.store.one('SELECT COALESCE(MAX(id),0) AS id FROM task_events WHERE task_id=?',
                                         (ctx.variables['task_id'],))
            event_cursor = cursor['id']
        using_fallback = False
        primary_error = None
        fb = node_fallback(self.node.get("fallback", INHERIT), primary.role)
        if fb and primary_limited(ctx, primary.role.backend):
            agent = await fallback_agent(ctx, primary, fb)
            using_fallback = True
        assignment = render_template(self.node.get("instructions", ""), ctx.variables, results)
        if qa_checks:
            # Saved tasks can retain an older QA role snapshot.
            assignment += ('\n\nThis assignment is a fresh checks pass. Report only commands you run in this pass. '
                           'A permission failure permits one scoped retry of that exact command in the same cwd '
                           'through the execution approval mechanism. Reap the original invocation first. '
                           'Never cite earlier turns or passes as retry evidence. Include command, cwd, '
                           'permission request and retry outcome with tool item IDs. Honor repository restrictions '
                           'and approval denials; never change sandbox configuration yourself.')
        from orchestrator.workflows.capture import capture_hint, capture_wait
        assignment += capture_hint(self.upstream, results)
        if self.caller:
            assignment += "\n\nYou are advising another agent. Do not edit files; return status done with your advice in summary and outputs."
        declared = self.node.get("outputs") or []
        requested = declared + [PLAN_SUMMARY_KEY] if self.summarize and PLAN_SUMMARY_KEY not in declared else declared
        if self.summarize:
            assignment += PLAN_SUMMARY_FORMAT
        message = render_inbound(role=self.node.get("label") or self.step_id, assignment=assignment,
                                 context=self._context(ctx, results), allowed_statuses=self.allowed,
                                 outputs=requested, relations=self.relations)
        full_message = message
        edits = agent.role.sandbox != "read-only" and not self.caller
        from orchestrator.workflows import ui_tests
        writes_code = edits and not qa_checks and bool(ctx.variables.get("task_worktree"))
        if edits:
            message += checkout_instructions(ctx)
        if writes_code:
            message += ui_tests.skill_text(ui_tests.orch_of(ctx))
        elif not edits and not self.caller:
            message += ui_tests.review_note(ctx.variables)
        cwd = ctx.variables.get("cwd")
        thread_key = f"{self.thread_key}:fallback" if using_fallback else self.thread_key
        fresh = qa_checks or bool(self.node.get("fresh_thread"))
        thread = await ctx.acquire_thread(agent, thread_key, cwd=cwd, fresh=fresh)
        pass_threads = [thread]
        await ctx.persist_step_thread(agent, thread)

        envelope, text, error = None, "", None
        pending, repairs, rounds = message, 0, 0
        allowed = self.allowed
        from orchestrator.workflows.capture import capture_attachments
        # Screenshots from an upstream capture go with the first turn as image inputs.
        images = capture_attachments(self.upstream, results)
        if not edits and not self.caller:
            images += ui_tests.attachments(ctx.variables)
        images = images or None
        label = self.node.get("label") or self.step_id
        spent: list[dict] = []
        entries: list[dict] = []

        def with_usage(output: dict) -> dict:
            entry = usage_entry(self.step_id, label, agent, spent)
            output["_usage"] = list(ctx.variables.get("_usage") or []) + entries + ([entry] if entry else [])
            return output

        while True:
            turn = await agent.send_message(thread, self._turn(pending, images if pending is message else None))
            spent.append(turn.token_usage or {})
            text = turn.full_text
            if not turn.ok:
                limited = is_limit_error(turn.error or "", text)
                if fb and not using_fallback and limited:
                    primary_error = turn.error or text or "Agent turn did not complete"
                    entry = usage_entry(self.step_id, label, agent, spent)
                    if entry:
                        entries.append(entry)
                    spent = []
                    agent = await switch_to_fallback(ctx, self.step_id, primary, fb, primary_error)
                    using_fallback = True
                    thread = await ctx.acquire_thread(agent, f"{self.thread_key}:fallback", cwd=cwd, fresh=fresh)
                    pass_threads.append(thread)
                    await ctx.persist_step_thread(agent, thread)
                    edits = agent.role.sandbox != "read-only" and not self.caller
                    message = full_message + (checkout_instructions(ctx) if edits else "")
                    pending, repairs = message, 0
                    continue
                failure = turn.error or "Agent turn did not complete"
                if limited:
                    # Every usable provider is limited: wait for the reset instead of failing.
                    await record_limit(ctx, agent.role.backend, turn.error or text)
                    reason = f"{agent.role.backend} limit: {turn.error or text}"
                    if primary_error:
                        reason = f"{primary.role.backend} limit: {primary_error}; {reason}"
                    return limit_pause(self.step_id, reason, with_usage({}),
                                       backends=[primary.role.backend, agent.role.backend])
                if using_fallback:
                    failure = f"Fallback {agent.role.backend} failed: {failure}"
                    if primary_error:
                        failure = f"Primary {primary.role.backend} failed: {primary_error}; {failure}"
                return StepResult(False, output=with_usage({f"{self.step_id}_text": text}), error=failure)
            try:
                envelope = parse_envelope(text, allowed_statuses=allowed, outputs=declared)
            except EnvelopeError as exc:
                repairs += 1
                if repairs > MAX_REPAIRS:
                    error = f"{self.step_id} did not return a valid result block: {exc}"
                    break
                pending = repair_prompt(str(exc), allowed, requested)
                continue
            if self.max_rounds and "blocked" in allowed and envelope.status == "blocked":
                decide = capture_wait(ctx.variables, self.upstream, results, envelope.next)
                if decide:
                    # Better screenshots are not coming; they never hold up the source review.
                    allowed = [status for status in allowed if status != "blocked"]
                    pending = decide + "\n\n" + repair_prompt("a decision from source is needed", allowed, requested)
                    continue
            if envelope.status == "needs_input" and "needs_input" not in self.table and rounds < MAX_QUESTION_ROUNDS:
                answers = await self._ask(ctx, envelope.questions)
                if answers is None:
                    error = "Timed out waiting for answers"
                    break
                rounds += 1
                pending = "Answers from the developer:\n" + answers + "\n\nContinue the assignment and end with the result block."
                continue
            break
        if error:
            return StepResult(False, output=with_usage({f"{self.step_id}_text": text}), error=error)

        if writes_code and envelope.status in SUCCESS:
            async def fix(request: str) -> str | None:
                nonlocal envelope, text
                turn = await agent.send_message(thread, self._turn(request))
                spent.append(turn.token_usage or {})
                if not turn.ok:
                    return None
                try:
                    reply = parse_envelope(turn.full_text, allowed_statuses=self.allowed, outputs=declared)
                except EnvelopeError:
                    # The first result still stands; what the agent committed is tested again either way.
                    return turn.full_text[-1500:]
                if reply.status in SUCCESS:
                    envelope, text = reply, turn.full_text
                return reply.summary
            await ui_tests.check(ctx, fix)

        if self.summarize:
            summaries = dict(ctx.variables.get("_graph_summaries") or {})
            summary = envelope.outputs.get(PLAN_SUMMARY_KEY, '').strip()
            # Presentation metadata must never alter the technical handoff.
            if PLAN_SUMMARY_KEY not in declared:
                envelope.outputs.pop(PLAN_SUMMARY_KEY, None)
            if summary:
                summaries[self.step_id] = {'label': self.node.get('label') or self.step_id, 'summary': summary}
            else:
                summaries.pop(self.step_id, None)
        data = envelope.to_dict()
        qa_stop = None
        if qa_checks and envelope.status == 'blocked':
            from orchestrator.workflows.qa_evidence import active_permission_claim, saved_permission_retry
            evidence = await saved_permission_retry(ctx, event_cursor, pass_threads)
            if (active_permission_claim(data, evidence)
                    or evidence['outstanding_commands']):
                verified = evidence['verified']
                reason = (f"{label} blocked: saved command events confirm the permission restriction persisted."
                          if verified else 'QA did not attempt the permitted retry in this pass, or its saved command evidence is incomplete.')
                qa_stop = {'step': self.step_id, 'verified': verified, 'reason': reason,
                           'evidence': evidence, 'threads': pass_threads,
                           'action': 'Inspect this pass\'s command evidence, then use Continue to authorize a fresh QA pass. Completed steps are retained.'}
                data['outputs']['permission_retry_evidence'] = json.dumps(evidence)
        if edits and ctx.variables.get("task_worktree"):
            from orchestrator.workflows.merge_request import _run
            try:
                head = await task_snapshot(ctx, committed_only=True)
                await _run(ctx.variables["task_worktree"], "git", "merge-base", "--is-ancestor",
                           ctx.variables["task_baseline"], head)
            except (OSError, RuntimeError, ValueError) as exc:
                return StepResult(False, output=with_usage({f"{self.step_id}_text": text}), error=f"Invalid task worktree: {exc}")
            data["artifacts"] = {**data.get("artifacts", {}), "commit": head}
        authors = dict(ctx.variables.get('_graph_authors') or {})
        authors[self.step_id] = {'role': getattr(agent.role, 'name', self.role),
                                 'thread_key': thread_key}
        results[self.step_id] = data
        visits = dict(ctx.variables.get("_graph_visits") or {})
        visits[self.step_id] = visits.get(self.step_id, 0) + 1
        output = with_usage({"_graph": results, "_graph_authors": authors, "_graph_visits": visits, f"{self.step_id}_summary": envelope.summary})
        if self.summarize:
            output["_graph_summaries"] = summaries
        if self.caller:
            return StepResult(True, output=output)
        if qa_stop:
            output['qa_permission_stop'] = qa_stop
            return StepResult(False, output=output, error=qa_stop['reason'] + ' ' + qa_stop['action'])
        if envelope.status == "blocked":
            handled = self._recapture(ctx, envelope, output, results)
            if handled:
                return handled
            handled = await self._blocked(ctx, envelope, output, (data.get("artifacts") or {}).get("commit"))
            if handled:
                return handled
        if envelope.status == "changes_requested" and self.max_rounds:
            handled = await self._review_loop(ctx, envelope, text, output)
            if handled:
                return handled
        elif envelope.status == "approved" and self.max_rounds and (ctx.variables.get("_review_rounds") or {}).get(self.step_id):
            # A later review of new work starts its own rounds.
            output["_review_rounds"] = {**ctx.variables["_review_rounds"], self.step_id: 0}
            output["_review_findings"] = {**(ctx.variables.get("_review_findings") or {}), self.step_id: []}
        target = self.table.get(envelope.status)
        if target:
            return StepResult(True, output=output, next_step=target)
        if envelope.status in SUCCESS:
            return StepResult(True, output=output, next_step="__end__")
        return StepResult(False, output=output, error=f"{self.node.get('label') or self.step_id} {envelope.status}: {envelope.summary}")

    def _recapture(self, ctx, envelope, output: dict, results: dict) -> StepResult | None:
        """Send a reviewer's blocked result back to the capture it names in ``next``.

        A reviewer blocked on bad screenshots cannot be helped by the implementer, so the
        capture runs again with the reviewer's reason, at most RECAPTURE_LIMIT times per
        commit. None means route as usual."""
        from orchestrator.workflows.capture import _captures, request_recapture
        target = (envelope.next or "").strip()
        captures = dict(_captures(self.upstream, results))
        if target not in captures:
            return None
        details = "\n".join(f"- {_finding_text(f)}" for f in envelope.findings if f)
        update = request_recapture(ctx.variables, self.step_id, target, (envelope.summary + "\n" + details).strip(),
                                   captures[target].get("commit"))
        if update is None:
            return None
        output.update(update)
        return StepResult(True, output=output, next_step=target)

    async def _blocked(self, ctx, envelope, output: dict, head: str | None) -> StepResult | None:
        """Handle a blocked result before normal routing. None means route as usual.

        Checks get one environment-preparation turn from the implementer and run
        again. After that, or when a node repeats the same blocked result on the
        same commit, the person is asked instead of failing or rerunning."""
        v = ctx.variables
        if head is None and v.get("task_worktree"):
            try:
                head = await task_snapshot(ctx, committed_only=True)
            except (OSError, RuntimeError, ValueError):
                head = None
        fingerprint = blocked_fingerprint(self.step_id, envelope.summary, head)
        seen = dict(v.get("_blocked_fingerprints") or {})
        earlier = list(seen.get(self.step_id) or [])
        seen[self.step_id] = (earlier + [fingerprint])[-10:]
        output["_blocked_fingerprints"] = seen
        label = self.node.get("label") or self.step_id
        details = "\n".join(f"- {_finding_text(f)}" for f in envelope.findings if f)
        if self.step_id in ENVIRONMENT_PREP_NODES and self.repairer:
            preps = dict(v.get("_environment_preps") or {})
            if preps.get(self.step_id, 0) < MAX_ENVIRONMENT_PREPS:
                preps[self.step_id] = preps.get(self.step_id, 0) + 1
                output["_environment_preps"] = preps
                return await self._prepare_environment(ctx, envelope.summary, details, output)
            question = (f"{label} is still blocked after the implementer prepared the environment:\n\n"
                        f"{envelope.summary}\n{details}")
        elif fingerprint in earlier:
            question = (f"{label} returned the same blocked result again on the same commit:\n\n"
                        f"{envelope.summary}\n{details}")
        else:
            return None
        question += ("\n\nFix the cause and reply retry, or write guidance for the next attempt. "
                     "Reply stop to end the run here.")
        ctx.variables.update(output)
        await ctx.persist()
        answer = await self._ask(ctx, [question], timeout=None)
        text = (answer or "").strip()
        if answer is None or text.lower().rstrip(".") in STOP_ANSWERS:
            return StepResult(False, output={**output, "_developer_stopped": True},
                              error=f"{label} blocked: {envelope.summary}")
        guidance = dict(v.get("_graph_guidance") or {})
        if text and not is_approval(text) and text.lower().rstrip(".") not in {"retry", "continue"}:
            guidance[self.step_id] = text
        output["_graph_guidance"] = guidance
        return StepResult(True, output=output, next_step=self.step_id)

    def _auto_approve(self, ctx, results) -> StepResult | None:
        """Approve without asking when the saved approval this node relies on still holds."""
        from orchestrator.workflows.approved_brief import skip_reason
        if self.node.get("skippable_if") != "approved_brief":
            return None
        reason = skip_reason(ctx.variables, self.upstream, results)
        if not reason:
            return None
        results[self.step_id] = {"status": "approved", "summary": reason, "outputs": {}, "findings": [],
                                 "artifacts": {}, "questions": [], "next": None, "legacy": False}
        visits = dict(ctx.variables.get("_graph_visits") or {})
        visits[self.step_id] = visits.get(self.step_id, 0) + 1
        approvals = list(ctx.variables.get("_auto_approvals") or []) + [
            {"step": self.step_id, "reason": reason, "brief": ctx.variables.get("approved_brief")}]
        return StepResult(True, output={"_graph": results, "_graph_visits": visits, "_auto_approvals": approvals,
                                        f"{self.step_id}_summary": reason},
                          next_step=self.table.get("approved") or "__end__")

    async def _skip_small_review(self, ctx, results) -> StepResult | None:
        """Approve a small, low-risk diff without an agent. None when the review runs."""
        from orchestrator.workflows.lanes import SKIPS
        from orchestrator.workflows.review_skip import mark, skip_reason
        v = ctx.variables
        visits = dict(v.get("_graph_visits") or {})
        # Work this node already judged, or that came back to it, is always reviewed.
        reason = None if visits.get(self.step_id) else await skip_reason(v, self.step_id)
        if not reason:
            return None
        note = f"Review skipped: {reason}. No agent reviewed this change."
        results[self.step_id] = {"status": "approved", "summary": note,
                                 "outputs": {key: note for key in self.node.get("outputs") or []},
                                 "findings": [], "artifacts": {}, "questions": [], "next": None, "legacy": False}
        visits[self.step_id] = 1
        skips = [s for s in v.get(SKIPS) or [] if s.get("step") != self.step_id]
        skips.append({"step": self.step_id, "label": self.node.get("label") or self.step_id, "reason": reason})
        return StepResult(True, output={"_graph": results, "_graph_visits": visits, SKIPS: skips, **mark(v, self.step_id),
                                        f"{self.step_id}_summary": note},
                          next_step=self.table.get("approved") or "__end__")

    async def _skip_by_lane(self, ctx, results) -> StepResult | None:
        """Record a skipped result when the task's lanes rule this node out. None when it runs."""
        from orchestrator.workflows.lanes import SKIPS, skip_reason
        v = ctx.variables
        reason = await skip_reason(self.node.get("run_if"), v)
        if not reason:
            return None
        status = next((s for s in ("done", "approved") if s in self.allowed), None)
        if not status:
            return None
        note = f"Skipped: {reason}."
        result = {"status": status, "summary": note,
                  "outputs": {key: note for key in self.node.get("outputs") or []},
                  "findings": [], "artifacts": {}, "questions": [], "next": None, "legacy": False}
        if self.node.get("kind") == "capture":
            result["outputs"] = {"screenshots": "Screenshots skipped: " + reason + "."}
            result["artifacts"] = {"capture": {"status": "skipped", "reason": reason + ".",
                                               "screenshots": [], "accessibility": []}}
        results[self.step_id] = result
        visits = dict(v.get("_graph_visits") or {})
        visits[self.step_id] = visits.get(self.step_id, 0) + 1
        skips = [s for s in v.get(SKIPS) or [] if s.get("step") != self.step_id]
        skips.append({"step": self.step_id, "label": self.node.get("label") or self.step_id, "reason": reason})
        output = {"_graph": results, "_graph_visits": visits, SKIPS: skips, f"{self.step_id}_summary": note}
        return StepResult(True, output=output, next_step=None if self.caller else (self.table.get(status) or "__end__"))

    async def _review_loop(self, ctx, envelope, text: str, output: dict) -> StepResult | None:
        """Ask the person when a review loop is not converging. None means route as usual.

        That is when this reviewer reaches its round limit, returns the same blocking
        findings several times in a row, or reports revision churn. The person can
        allow more rounds (optionally with guidance for the author), accept the work
        as it is, or stop."""
        v = ctx.variables
        label = self.node.get("label") or self.step_id
        rounds = dict(v.get("_review_rounds") or {})
        count = rounds.get(self.step_id, 0) + 1
        rounds[self.step_id] = count
        output["_review_rounds"] = rounds
        history = dict(v.get("_review_findings") or {})
        prints = (list(history.get(self.step_id) or []) + [findings_fingerprint(envelope.findings, envelope.summary)])[-SAME_FINDINGS_LIMIT:]
        history[self.step_id] = prints
        output["_review_findings"] = history
        repeated = len(prints) == SAME_FINDINGS_LIMIT and len(set(prints)) == 1
        churn = count >= 2 and REVISION_CHURN_MARKER.search(text or "")
        if count < self.max_rounds and not repeated and not churn:
            return None
        if repeated:
            reason = f"{label} returned the same blocking findings {SAME_FINDINGS_LIMIT} times in a row."
        elif churn:
            reason = f"{label} reports that each fix introduces a new blocking finding in the same area."
        else:
            reason = f"{label} requested changes {count} times, the limit for this review."
        details = "\n".join(f"- {_finding_text(f)}" for f in envelope.findings if f)
        question = (f"{reason}\n\n{envelope.summary}\n{details}\n\nReply continue to allow one more fix, "
                    "or write guidance for it. Reply approve to accept the work as it is, "
                    "or stop to end the run here.")
        ctx.variables.update(output)
        await ctx.persist()
        answer = await self._ask(ctx, [question], timeout=None)
        reply = (answer or "").strip()
        word = reply.lower().rstrip(".")
        if answer is None or word in STOP_ANSWERS:
            return StepResult(False, output={**output, "_developer_stopped": True},
                              error=f"{label} review did not converge: {envelope.summary}")
        # Any other answer allows one more fix; if the review still requests changes, the person is asked again.
        rounds[self.step_id] = self.max_rounds - 1
        history[self.step_id] = []
        if is_approval(reply):
            results = dict(output["_graph"])
            results[self.step_id] = {**results[self.step_id], "status": "approved",
                                     "summary": f"Accepted by the developer after {count} review rounds. {envelope.summary}"}
            output["_graph"] = results
            return StepResult(True, output=output, next_step=self.table.get("approved") or "__end__")
        target = self.table.get("changes_requested")
        if reply and word not in CONTINUE_ANSWERS and target:
            guidance = dict(v.get("_graph_guidance") or {})
            guidance[target] = reply
            output["_graph_guidance"] = guidance
        return None

    async def _prepare_environment(self, ctx, summary: str, details: str, output: dict) -> StepResult:
        agent = ctx.get_agent_for_role(self.repairer)
        if not agent:
            return StepResult(False, output=output, error=f"No running agent for profile '{self.repairer}'")
        message = ENVIRONMENT_PREP.format(summary=summary, details=details) + checkout_instructions(ctx)
        prep_id = f"{self.step_id}-environment"
        turn, used, limit = await send_with_fallback(ctx, prep_id, agent, f"graph:{prep_id}", message,
                                                     cwd=ctx.variables.get("cwd"), fresh=True)
        if limit:
            return limit_pause(self.step_id, limit, output, backends=[agent.role.backend, used.role.backend])
        if not turn.ok:
            return StepResult(False, output=output, error=f"Environment preparation failed: {turn.error or 'no reply'}")
        reports = dict(ctx.variables.get("_environment_reports") or {})
        reports[self.step_id] = turn.full_text[-6000:]
        output["_environment_reports"] = reports
        # The checks run again with the setup report as their environment handoff.
        return StepResult(True, output=output, next_step=self.step_id)

    async def _ask(self, ctx, questions: list[str], kind: str = "text", timeout: float | None = 3600, options=None, channel=None) -> str | dict | None:
        service = getattr(ctx.registry, "task_service", None)
        if not service:
            return None
        from orchestrator.workflows.engine import _execution
        label = self.node.get('label') or self.step_id
        if len(questions) == 1:
            prompt = f"**{label} needs input**\n\n{questions[0]}"
        else:
            prompt = f"**{label} needs input**\n\n" + "\n\n".join(f"### Question {i}\n\n{q}" for i, q in enumerate(questions, 1))
        try:
            return await service.request_input(ctx.variables.get("task_id"), prompt, kind=kind,
                                               execution_id=_execution.get(), timeout=timeout, options=options,
                                               **({'channel': channel} if channel is not None else {}))
        except TimeoutError:
            return None

    async def _mark_waiting(self, ctx, waiting: bool) -> None:
        """Durably record that this node only waits on a person.

        A service stop during such a wait is not a failure: startup reopens the
        same node, which asks again (human nodes have no other side effects).
        """
        record = await ctx.store.get_workflow_run(ctx.run_id)
        if not record:
            return
        if waiting:
            record.state[WAITING_FOR_HUMAN] = self.step_id
        elif record.state.pop(WAITING_FOR_HUMAN, None) is None:
            return
        await ctx.save_owned_run(record)

    async def _human(self, ctx, results) -> StepResult:
        prompt = render_template(self.node.get("instructions", ""), ctx.variables, results)
        summaries = [f"- {nid}: {results[nid].get('summary', '')}" for nid in self.upstream if nid in results]
        if summaries:
            prompt += "\n\nLatest results:\n" + "\n".join(summaries)
        from orchestrator.workflows.lanes import skipped_lines
        skipped = skipped_lines(self.lane_nodes, ctx.variables)
        if skipped:
            prompt += "\n\nSkipped for this task:\n" + "\n".join(skipped)
        reviewing = "changes_requested" in self.allowed
        if reviewing and self.node.get("skippable_if"):
            skipped = self._auto_approve(ctx, results)
            if skipped:
                return skipped
        saved = ctx.variables.get('_graph_summaries') or {}
        options = [{'type': 'plan_summary', 'node': nid, 'label': saved[nid]['label'],
                    'summary': saved[nid]['summary']} for nid in self.upstream
                   if nid in results and nid in saved] if reviewing else None
        design = design_review_options(self.upstream, results, ctx.variables) if reviewing else []
        from orchestrator.workflows.capture import screenshot_options
        # The run's latest screenshots, even when a reviewer sits between capture and this person.
        screenshots = screenshot_options(list(results), results, ctx.run_id)
        from orchestrator.workflows import ui_tests
        screenshots += ui_tests.gallery(ctx.variables, ctx.run_id)
        if ui_tests.summary(ctx.variables):
            prompt += "\n\n" + ui_tests.summary(ctx.variables)
        if screenshots:
            options = [*(options or []), *screenshots]
        if reviewing:
            options += component_choice_options(self.upstream, results) + design
            if self.author:
                return await self._review(ctx, results, prompt, options)
        await self._mark_waiting(ctx, True)
        # No agent turn is held open, so a person may answer whenever they return.
        answer = await self._ask(ctx, [prompt], kind="review" if reviewing else "text", timeout=None, options=options)
        await self._mark_waiting(ctx, False)
        if answer is None:
            return StepResult(False, error="Timed out waiting for human input")
        status = "done"
        if reviewing:
            approved = is_approval(answer)
            status = "approved" if approved else "changes_requested"
        results[self.step_id] = {"status": status, "summary": answer, "outputs": {}, "findings": [],
                                 "artifacts": {}, "questions": [], "next": None, "legacy": False}
        visits = dict(ctx.variables.get("_graph_visits") or {})
        visits[self.step_id] = visits.get(self.step_id, 0) + 1
        target = self.table.get(status)
        output = {"_graph": results, "_graph_visits": visits, f"{self.step_id}_summary": answer}
        if status == "approved" and design:
            # Approving a Claude Design result makes its folder the design downstream nodes read.
            from orchestrator.design_files import DESIGN_FILE_VARIABLE, normalize_design_file
            try:
                output[DESIGN_FILE_VARIABLE] = normalize_design_file(design[-1]["folder"])
            except ValueError as exc:
                return StepResult(False, error=f"The approved design folder is not valid: {exc}")
            from orchestrator.workflows.approved_brief import APPROVED_BRIEF, record
            # A later approval marked skippable_if: approved_brief can rely on this one.
            output[APPROVED_BRIEF] = record(output[DESIGN_FILE_VARIABLE], self.step_id)
            results[self.step_id]["outputs"] = {"design_file": output[DESIGN_FILE_VARIABLE]}
        return StepResult(True, output=output, next_step=target or "__end__")

    def _review_state(self, ctx, results):
        author = {**self.author, **(ctx.variables.get('_graph_authors') or {}).get(self.author['id'], {})}
        visits = ctx.variables.get('_graph_visits') or {}
        saved = ctx.variables.get('_graph_summaries') or {}
        state = (ctx.variables.get('_graph_approvals') or {}).get(self.step_id)
        if state and state['author_visit'] == visits.get(author['id'], 0) and state['step_visit'] == visits.get(self.step_id, 0):
            if state['status'] == 'replying':
                state.update(status='waiting', error=f"{author['role']} didn't reply before the service restarted. Your message is saved; send it again.")
            return state
        result = results.get(author['id'], {})
        questions = normalise_questions(result)
        outputs = copy.deepcopy(result.get('outputs') or {})
        context, instructions = instruction_context(self.node.get('instructions', ''), ctx.variables, results)
        state = {'type': 'review_state', 'id': uuid.uuid4().hex,
            'step': {'id': self.step_id, 'label': self.node.get('label') or self.step_id},
            'author': {'step': author['id'], 'label': author['label'], 'role': author['role']},
            'author_visit': visits.get(author['id'], 0), 'step_visit': visits.get(self.step_id, 0),
            'context': context, 'instructions': instructions,
            'summary': saved.get(author['id'], {}).get('summary') or result.get('summary', ''),
            'other_summaries': [{**node, 'summary': saved.get(node['id'], {}).get('summary') or results.get(node['id'], {}).get('summary', '')} for node in self.context_nodes],
            'questions': questions, 'question_sequence': len(questions), 'answers': {}, 'revision': 0, 'revisions': [],
            'messages': [], 'status': 'waiting', 'error': None, 'actions': {},
            'supporting': supporting_results(self.context_nodes, self.node.get('instructions', ''), results)}
        append_revision(state, {'outputs': outputs, 'markdown': result_markdown(outputs, author['outputs'], {'questions'} if questions else (), result.get('summary', ''))}, author['role'])
        return state

    async def _discuss(self, ctx, state, channel, action):
        role = state['author']['role']
        try:
            await ctx.store.task_status(ctx.variables.get('task_id'), 'waiting_input', f'{role} is replying', expected=('waiting_input',))
            agent = ctx.get_agent_for_role(role)
            thread = await ctx.acquire_thread(agent, (ctx.variables.get('_graph_authors') or {}).get(self.author['id'], {}).get('thread_key', f"graph:{self.author['id']}"), cwd=ctx.variables.get('cwd'))
            # acquire_thread persists the checkpoint mapping. Keep the durable
            # thread history linked to the author execution, not this human node.
            message = ('The developer is reviewing your result at ' + state['step']['label'] +
                '. Do not edit repository files, run commands that change files, or approve anything. '
                'Answer the latest message. If asked to change the result, return the complete revised outputs. '
                'Return only JSON {"reply": string, "outputs": object|null} using output keys ' + json.dumps(self.author['outputs']) +
                '. You may also include plan_summary with an updated plain-language summary; it is presentation metadata only' +
                '. Current revision, questions, answers, discussion and latest message:\n' + json.dumps({
                    'outputs': state['revisions'][-1]['outputs'], 'questions': state['questions'],
                    'answers': state['answers'], 'discussion': state['messages'], 'latest_message': state['messages'][-1]['text']}))
            reply = await discussion_turn(ctx, agent, thread, message)
            changed = reply.get('outputs')
            summary = None
            if isinstance(changed, dict):
                changed = dict(changed)
                summary = changed.pop(PLAN_SUMMARY_KEY, None)
                if summary is not None and (not isinstance(summary, str) or not summary.strip()):
                    raise ValueError('The author returned an invalid summary')
            if changed is not None and (not isinstance(changed, dict) or set(changed) - set(self.author['outputs'])):
                raise ValueError('The author returned invalid revised outputs')
            revised = changed is not None and ({**state['revisions'][-1]['outputs'], **changed} != state['revisions'][-1]['outputs']
                or summary is not None and summary != state['summary'])
            if revised:
                outputs = {**state['revisions'][-1]['outputs'], **changed}
                if summary is not None:
                    state['summary'] = summary
                if 'questions' in changed:
                    questions = normalise_questions({'outputs': outputs})
                    existing = {q['text']: q['id'] for q in state['questions']}
                    next_id = state.get('question_sequence', max((int(q['id'][1:]) for q in state['questions']), default=0))
                    for question in questions:
                        if question['text'] in existing:
                            question['id'] = existing[question['text']]
                        else:
                            next_id += 1
                            question['id'] = f'q{next_id}'
                    state['questions'] = questions
                    state['question_sequence'] = next_id
                append_revision(state, {'outputs': outputs, 'markdown': result_markdown(outputs, self.author['outputs'], {'questions'}, state['summary'])}, role)
            state['messages'].append({'role': 'assistant', 'text': reply['reply'], 'at': datetime.now(timezone.utc).isoformat(), **({'revision': state['revision']} if revised else {})})
        except Exception as exc:
            state['error'] = str(exc)
        else:
            state['error'] = None
        state['status'] = 'waiting'
        await ctx.store.task_status(ctx.variables.get('task_id'), 'waiting_input', 'Approval needed', expected=('waiting_input',))
        await channel.persist()

    async def _review(self, ctx, results, prompt, options):
        state = self._review_state(ctx, results)
        options = [*options, state]
        channel = ReviewChannel(ctx, self.step_id, state, options)
        await channel.persist()
        await self._mark_waiting(ctx, True)
        ask = asyncio.create_task(self._ask(ctx, [prompt], kind='review', timeout=None, options=options, channel=channel))
        queued = None
        try:
            while not ask.done():
                queued = asyncio.create_task(channel.queue.get())
                done, _ = await asyncio.wait({ask, queued}, return_when=asyncio.FIRST_COMPLETED)
                if ask in done:
                    break
                await self._discuss(ctx, state, channel, queued.result())
            answer = await ask
        finally:
            for task in (ask, queued):
                if task and not task.done():
                    task.cancel()
            await asyncio.gather(*(task for task in (ask, queued) if task), return_exceptions=True)
        await self._mark_waiting(ctx, False)
        if answer is None:
            return StepResult(False, error='Timed out waiting for human input')
        if isinstance(answer, dict):
            status, message = answer['decision'], answer.get('message', '')
            state['answers'].update({a['id']: a['answer'] for a in answer.get('answers', [])})
        else:
            status = 'approved' if is_approval(answer) else 'changes_requested'
            message = answer
        summary = approval_summary(status, message, state)
        if status == 'approved' and state['revision'] > 1:
            results[self.author['id']]['outputs'] = {k: v for k, v in state['revisions'][-1]['outputs'].items() if k != PLAN_SUMMARY_KEY}
        results[self.step_id] = {'status': status, 'summary': summary,
            'outputs': {'decision': status, 'approved_revision': state['revision'] if status == 'approved' else None,
                'answers': [{'question': q['text'], 'answer': state['answers'].get(q['id'], '')} for q in state['questions']],
                'discussion': state['messages']}, 'findings': [], 'artifacts': {}, 'questions': [], 'next': None, 'legacy': False}
        visits = dict(ctx.variables.get('_graph_visits') or {})
        visits[self.step_id] = visits.get(self.step_id, 0) + 1
        ctx.variables.get('_graph_approvals', {}).pop(self.step_id, None)
        return StepResult(True, output={'_graph': results, '_graph_visits': visits,
            '_graph_approvals': ctx.variables.get('_graph_approvals', {}), f'{self.step_id}_summary': summary}, next_step=self.table.get(status) or '__end__')


def compile_graph(graph: GraphDef, profiles: dict[str, Any], reserved: set[str] = frozenset(),
                  preamble: list[Step] | None = None, capture_check: bool = False) -> Workflow:
    """``preamble`` steps run first, before the worktree is prepared (for example, feedback guards).

    ``capture_check`` adds a step after worktree preparation that proves screenshot capture works
    in the repository before any agent node runs, when the graph has a capture node."""
    errors = validate_graph(graph, profiles, reserved)
    if errors:
        raise GraphError(errors)
    if any(n.kind == 'step' for n in graph.nodes):
        from orchestrator.workflows.step_types import build_steps
        settings = graph.settings
        workflow = Workflow(name=graph.name, description=graph.description, steps=build_steps(graph.nodes),
            max_iterations=graph.max_iterations, **{key: copy.deepcopy(settings[key]) for key in (
                'initial_variables', 'publication_policy', 'review_policy', 'ux_policy_version',
                'role_overrides', 'internal', 'group') if key in settings})
        if settings.get('feedback_models'):
            from orchestrator.workflows.feedback import apply_feedback_models
            apply_feedback_models(workflow)
        return workflow
    sources = review_sources(graph)
    advisor_ids = {e.target for e in graph.edges if e.relation == "consult"}
    lane_nodes = [{"id": n.id, "label": n.label or n.id, "run_if": n.run_if} for n in graph.nodes if n.run_if]

    def build(node: Node, caller: str | None = None) -> GraphNodeStep:
        author = None
        context_nodes = []
        if node.kind == 'human' and 'changes_requested' in statuses(graph, node):
            candidates = [routes(graph, node).get('changes_requested')] + [e.source for e in graph.edges if e.relation == 'review' and e.target == node.id] + inputs(graph, node.id)
            author_node = next((graph.node(nid) for nid in candidates if nid and graph.node(nid) and graph.node(nid).kind == 'agent'), None)
            if author_node:
                author = {'id': author_node.id, 'label': author_node.label or author_node.id, 'role': author_node.profile, 'outputs': author_node.outputs}
                referenced = {m.group(1).split('.')[0] for m in _TEMPLATE.finditer(node.instructions)} | set(inputs(graph, node.id))
                context_nodes = [{'id': n.id, 'label': n.label or n.id, 'role': n.profile} for n in graph.nodes if n.kind == 'agent' and n.id != author_node.id and n.id in referenced]
        return GraphNodeStep(
            node.id, name=node.label or node.id, graph=graph.name,
            node={k: v for k, v in vars(node).items() if k not in {"position", "step", "config"}},
            allowed=["done", "blocked"] if caller else statuses(graph, node),
            table={} if caller else routes(graph, node),
            upstream=[] if caller else inputs(graph, node.id),
            relations=relation_notes(graph, node.id),
            advisors=[build(graph.node(a), node.id) for a in consults(graph, node.id)] if not caller else [],
            caller=caller, author=author, context_nodes=context_nodes,
            reviews=[] if caller else [e.source for e in graph.edges if e.relation == "review" and e.target == node.id],
            summarize=not caller and node.id in sources,
            repairer=None if caller else repairer(graph, node),
            max_rounds=None if caller or node.kind != "agent" else review_rounds(graph, node),
            reviews_changes=not caller and skippable_review(graph, node, profiles),
            lane_nodes=lane_nodes if node.kind == "human" else None,
        )

    order = [graph.entry] + [n.id for n in graph.nodes if n.id != graph.entry and n.id not in advisor_ids]
    steps: list[Step] = list(preamble or [])
    if graph.prepare_worktree:
        from orchestrator.workflows.merge_request import PrepareWorktreeStep
        steps.append(PrepareWorktreeStep(step_id="prepare-worktree", name="Prepare Task Worktree"))
        capture = next((n for n in graph.nodes if n.kind == "capture"), None)
        if capture_check and capture and not graph.node("capture-check"):
            from orchestrator.workflows.capture import CAPTURE_PROFILE, CaptureCheckStep
            steps.append(CaptureCheckStep(capture.profile or CAPTURE_PROFILE))
    steps += [build(graph.node(nid)) for nid in order]
    from orchestrator.design_files import DESIGN_FILE_VARIABLE, NO_DESIGN_FILE, references_design_file
    design_roles = sorted({n.profile for n in graph.nodes if n.profile and references_design_file([n.instructions])})
    initial_variables = {"_graph": {}, "_graph_visits": {}, "_graph_summaries": {}, "_limited_backends": [], "_fallbacks": []}
    if design_roles:
        # Runs started without a design file render "none" instead of the raw placeholder.
        initial_variables[DESIGN_FILE_VARIABLE] = NO_DESIGN_FILE
    return Workflow(
        name=graph.name,
        description=graph.description or "Custom agent workflow",
        steps=steps,
        initial_variables=initial_variables,
        max_iterations=graph.max_iterations,
        design_roles=design_roles,
        design_stage=any(n.kind == "design" for n in graph.nodes),
    )


def preview_graph(graph: GraphDef, profiles: dict[str, Any], sample_task: str = "Example task") -> list[dict[str, Any]]:
    """Render each node's first inbound message without running any agent."""
    if any(n.kind == 'step' for n in graph.nodes):
        return [{'node': n.id, 'kind': n.kind, 'profile': n.profile, 'fallback': None,
                 'routes': {e.condition: e.target for e in graph.edges if e.source == n.id},
                 'message': ({**n.config.get('args', {}), **n.config.get('attrs', {})}).get('message_template',
                     ({**n.config.get('args', {}), **n.config.get('attrs', {})}).get('review_template', ''))}
                for n in graph.nodes]
    variables = {"task_description": sample_task, "cwd": "/path/to/checkout"}
    previews = []
    sources = review_sources(graph)
    for node in graph.nodes:
        advisor_of = next((e.source for e in graph.edges if e.relation == "consult" and e.target == node.id), None)
        allowed = ["done", "blocked"] if advisor_of else statuses(graph, node)
        context = {"task": sample_task, "workspace": {"cwd": variables["cwd"]},
                   "upstream": {nid: {"status": "…", "summary": f"(result from {nid})"} for nid in inputs(graph, node.id)}}
        summarize = not advisor_of and node.id in sources
        requested = node.outputs + [PLAN_SUMMARY_KEY] if summarize and PLAN_SUMMARY_KEY not in node.outputs else node.outputs
        previews.append({
            "node": node.id, "kind": node.kind, "profile": node.profile,
            "fallback": node_fallback(node.fallback, profiles[node.profile])
            if node.kind == "agent" and node.profile in profiles else None,
            "routes": {} if advisor_of else routes(graph, node),
            "message": render_inbound(role=node.label or node.id,
                                      assignment=render_template(node.instructions, variables, {}) + (PLAN_SUMMARY_FORMAT if summarize else ""),
                                      context=context, allowed_statuses=allowed,
                                      outputs=requested, relations=relation_notes(graph, node.id))
            if node.kind == "agent" else render_template(node.instructions, variables, {}),
        })
    return previews
