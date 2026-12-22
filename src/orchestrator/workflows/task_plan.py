"""Task plans from the "Interview me" chat: validation, temporary workflows, starting items.

A plan is ``{brief, items, rationale, manual_steps}``. Each item is one of:

- ``workflow``: a workflow the interviewer builds for this item
  (``temp_workflow`` graph JSON plus any new ``temp_profiles``). Saved workflows
  are never used from a plan. Agent nodes follow the team rule: profiles that
  write to the checkout run on Codex (mechanical work), read-only profiles run
  on Claude (thinking: planning, review, advice).
- ``chat``: a single agent session (a ``kind='agent'`` task) with one profile.
- ``human``: a step the developer does, with ``done_when`` ``manual`` or
  ``design_folder``. A design step names its folder in ``design`` (the slug of
  ``design/<slug>/``) and is done when that folder is complete, see
  ``design_files.design_status``.

Workflow and chat items carry their own ``acceptance`` lines. A plan with
several agent items must give each one its own, so a task never sees the
criteria of work another item does (a backend-only item judged against UI
criteria fails its UX gate). The brief's ``acceptance`` describes the whole plan.
The brief's ``assumptions`` reach every item's prompt; its ``open_questions`` are
shown to the developer only.

``roles`` maps a profile to ``{model, effort}`` overrides for that item only.

Temporary workflows never enter the workflow list. Their graph is stored in the
task's ``settings.graph`` (with ``settings.temp_profiles``) and compiled under a
content-derived ``temp-<hash>`` name when the task is submitted and again when
the service starts, so runs, progress and recovery resolve them like any other.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from typing import Any

from orchestrator.design_files import DESIGN_SLUG
from orchestrator.workflows.capture import add_visual_review
from orchestrator.roles.loader import RoleConfig

ITEM_KINDS = ("workflow", "chat", "human")
DONE_WHEN = ("manual", "design_folder")
TEMP_PREFIX = "temp-"
DEFAULT_CHAT_PROFILE = "implementer"
# Node kinds a plan's workflow may use. Claude Design stays out: designs come from
# a human item. A capture node is the cheap visual check the interviewer adds to
# visual UI work (workflows/capture.py); it must hand its screenshots to a node.
PLAN_NODE_KINDS = ("agent", "human", "capture")
MECHANICAL_BACKEND = "codex"
THINKING_BACKEND = "claude"


def _value(profile, key):
    return getattr(profile, key, None) if isinstance(profile, RoleConfig) else (profile or {}).get(key)


def expected_backend(profile) -> str:
    """Codex for profiles that write (mechanical work), Claude for read-only ones (thinking)."""
    return THINKING_BACKEND if _value(profile, "sandbox") == "read-only" else MECHANICAL_BACKEND


def _team_rule(graph: dict[str, Any], profiles: dict[str, Any], path: str, problems) -> None:
    for i, node in enumerate(graph.get("nodes") or []):
        if not isinstance(node, dict):
            continue
        where = f"{path}.nodes[{i}]"
        kind = node.get("kind") or "agent"
        if kind not in PLAN_NODE_KINDS:
            _problem(problems, f"{where}.kind", "plan workflows use only agent, human and capture nodes; "
                                                "designs come from a human item")
            continue
        if kind == "capture" and not any(e.get("from") == node.get("id") for e in graph.get("edges") or []
                                         if isinstance(e, dict)):
            _problem(problems, f"{where}", "a capture node must hand its screenshots to the review "
                                           "or human node that judges them")
        if kind == "capture":
            # The first round with real screenshots finds layout problems; two rounds stopped a task for the developer.
            for j, edge in enumerate(graph.get("edges") or []):
                rounds = edge.get("max_rounds") if isinstance(edge, dict) and edge.get("relation") == "review" else None
                if isinstance(rounds, int) and rounds < 3:
                    _problem(problems, f"{path}.edges[{j}].max_rounds",
                             "a workflow with screenshot review needs at least 3 review rounds")
        profile = profiles.get(node.get("profile")) if kind in ("agent", "capture") else None
        if profile is None:
            continue
        backend, wanted = _value(profile, "backend"), expected_backend(profile)
        if backend != wanted:
            work = "writes to the checkout (mechanical work)" if wanted == MECHANICAL_BACKEND else \
                "is read-only (thinking work)"
            _problem(problems, f"{where}.profile", f"'{node.get('profile')}' {work}, so it must run on {wanted}, "
                                                   f"not {backend}; pick or add a {wanted} profile")


def temp_name(graph: dict[str, Any], profiles: list[dict[str, Any]]) -> str:
    body = json.dumps({"graph": {k: v for k, v in graph.items() if k != "name"}, "profiles": profiles}, sort_keys=True)
    return TEMP_PREFIX + hashlib.sha256(body.encode()).hexdigest()[:12]


def is_temporary(orch, name: str | None) -> bool:
    return bool(name) and name in getattr(orch, "temp_workflows", set())


def known_profiles(orch, temp_profiles: list[dict[str, Any]]) -> dict[str, RoleConfig]:
    known = dict(orch.roles)
    for profile in temp_profiles:
        known.setdefault(profile["name"], RoleConfig(**profile))
    return known


def register_temp(orch, graph_data: Any, temp_profiles: Any = None):
    """Compile a temporary workflow and register it under its ``temp-<hash>`` name."""
    from orchestrator.profiles import role_from_config
    from orchestrator.workflows.graph import GraphError, compile_graph, parse_graph
    if not isinstance(graph_data, dict):
        raise ValueError("graph must be a workflow object")
    if temp_profiles is not None and not isinstance(temp_profiles, list):
        raise ValueError("temp_profiles must be a list")
    profiles = []
    for raw in temp_profiles or []:
        try:
            profiles.append(asdict(role_from_config(raw, new=True)))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Temporary profile: {exc}") from None
    name = temp_name(graph_data, profiles)
    existing = orch.workflows.get(name)
    if existing is not None and is_temporary(orch, name):
        return existing, profiles
    graph, errors = parse_graph({**graph_data, "name": name})
    if graph is None or errors:
        raise ValueError("Temporary workflow: " + "; ".join(f"{e['path']}: {e['message']}" for e in errors))
    reserved = set(orch.workflows) - {name}
    try:
        workflow = compile_graph(graph, known_profiles(orch, profiles), reserved, capture_check=True)
    except GraphError as exc:
        raise ValueError("Temporary workflow: " + "; ".join(f"{e['path']}: {e['message']}" for e in exc.errors)) from None
    workflow.internal = True
    workflow.description = workflow.description or "Temporary workflow"
    orch.workflows[name] = workflow
    orch.temp_workflows.add(name)
    return workflow, profiles


async def restore_temp_workflows(orch) -> None:
    """Re-register the temporary workflows that stored tasks reference."""
    import logging
    rows = await orch.store.rows("SELECT task_id, settings_json FROM tasks WHERE json_extract(settings_json, '$.graph') IS NOT NULL")
    for row in rows:
        settings = row["settings"]
        try:
            workflow, _ = register_temp(orch, settings["graph"], settings.get("temp_profiles"))
        except ValueError as exc:
            logging.getLogger(__name__).warning("Temporary workflow of task %s is not runnable: %s", row["task_id"], exc)
            continue
        if settings.get("workflow") != workflow.name:
            logging.getLogger(__name__).warning("Task %s temporary workflow changed name; it now compiles as %s",
                                                row["task_id"], workflow.name)


def apply_role_settings(roles: dict[str, dict[str, Any]], overrides: Any) -> None:
    """Per-task ``{profile: {model, effort}}`` overrides on the resolved role configs."""
    from orchestrator.providers import get_provider
    if overrides is None:
        return
    if not isinstance(overrides, dict):
        raise ValueError("role_settings must be an object")
    for name, values in overrides.items():
        if name not in roles:
            raise ValueError(f"role_settings names '{name}', which this workflow does not use")
        if not isinstance(values, dict) or set(values) - {"model", "effort"}:
            raise ValueError(f"role_settings.{name} accepts only model and effort")
        if values.get("model"):
            if not isinstance(values["model"], str):
                raise ValueError(f"role_settings.{name}.model must be a string")
            roles[name]["model"] = values["model"]
        if values.get("effort"):
            if values["effort"] not in get_provider(roles[name]["backend"]).capabilities.reasoning_effort_levels:
                raise ValueError(f"role_settings.{name}.effort is not supported by {roles[name]['backend']}")
            roles[name]["effort"] = values["effort"]


# ── Validation ──────────────────────────────────────────────────────────


def _problem(problems, path, message):
    problems.append({"path": path, "message": message})


def _cycle(items: list[dict[str, Any]]) -> list[str] | None:
    graph = {item["id"]: [d for d in item.get("depends_on") or [] if isinstance(d, str)] for item in items}
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node):
        state[node] = 1
        stack.append(node)
        for dep in graph.get(node, []):
            if dep not in graph:
                continue
            if state.get(dep) == 1:
                return stack[stack.index(dep):] + [dep]
            if not state.get(dep):
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for node in graph:
        if not state.get(node):
            found = visit(node)
            if found:
                return found
    return None


def _role_settings(orch, raw: Any, profiles: dict[str, Any], path: str, problems) -> dict[str, dict[str, str]]:
    from orchestrator.providers import get_provider
    if raw in (None, {}):
        return {}
    if not isinstance(raw, dict):
        _problem(problems, path, "must map profile names to {model, effort}")
        return {}
    clean = {}
    for name, values in raw.items():
        where = f"{path}.{name}"
        profile = profiles.get(name)
        if profile is None:
            _problem(problems, where, f"unknown profile '{name}'")
            continue
        if not isinstance(values, dict) or set(values) - {"model", "effort"}:
            _problem(problems, where, "accepts only model and effort")
            continue
        backend = profile.backend if isinstance(profile, RoleConfig) else profile["backend"]
        entry = {}
        if values.get("model"):
            if not isinstance(values["model"], str):
                _problem(problems, f"{where}.model", "must be a string")
            elif values["model"].startswith("claude") != (backend == "claude"):
                _problem(problems, f"{where}.model", f"'{values['model']}' is not a {backend} model")
            else:
                entry["model"] = values["model"]
        if values.get("effort"):
            levels = get_provider(backend).capabilities.reasoning_effort_levels
            if values["effort"] not in levels:
                _problem(problems, f"{where}.effort", f"must be one of {', '.join(levels)}")
            else:
                entry["effort"] = values["effort"]
        if entry:
            clean[name] = entry
    return clean


def _skip(node: dict[str, Any], item_lanes: dict[str, Any] | None) -> str | None:
    """Why lanes rule this node out, or None when it runs (or the diff decides)."""
    run_if = node.get("run_if")
    if not run_if or not item_lanes:
        return None
    if run_if == "ui" and item_lanes.get("ui") is False:
        return item_lanes.get("reason") or "No UI work"
    if run_if == "standard" and item_lanes.get("mode") == "quick":
        return item_lanes.get("reason") or "Quick mode"
    return None


def _chain(nodes: list[dict[str, Any]], profiles: dict[str, Any], overrides: dict[str, dict[str, str]],
           item_lanes: dict[str, Any] | None) -> list[dict[str, Any]]:
    chain = []
    for node in nodes:
        profile_name = node.get("profile")
        if not profile_name and node.get("kind") not in ("human", "design", "capture"):
            continue  # Plumbing steps (worktree setup, gates, checks) are not worth a chip.
        profile = profiles.get(profile_name) if profile_name else None
        values = asdict(profile) if isinstance(profile, RoleConfig) else profile or {}
        override = overrides.get(profile_name or "", {})
        entry = {"id": node.get("id"), "label": node.get("label") or node.get("id"),
                 "kind": node.get("kind") or "agent", "profile": profile_name,
                 "model": override.get("model") or values.get("model"),
                 "effort": node.get("effort") or override.get("effort") or values.get("effort")}
        reason = _skip(node, item_lanes)
        if reason:
            entry["skipped"] = reason
        chain.append({key: value for key, value in entry.items() if value is not None})
    return chain


async def validate_plan(orch, raw: Any) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """Normalize a proposed plan. Returns (plan or None, problems); a plan with problems cannot start."""
    from orchestrator.builder_assistant import check_proposal
    problems: list[dict[str, str]] = []
    if not isinstance(raw, dict):
        return None, [{"path": "", "message": "the plan is not a JSON object"}]
    brief = raw.get("brief") if isinstance(raw.get("brief"), dict) else {}
    if not isinstance(brief.get("title"), str) or not brief["title"].strip():
        _problem(problems, "brief.title", "the brief needs a title")

    def strings(value):
        return [v.strip() for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []

    clean_brief = {"title": str(brief.get("title") or "").strip(), "goal": str(brief.get("goal") or "").strip(),
                   "scope": strings(brief.get("scope")), "out_of_scope": strings(brief.get("out_of_scope")),
                   "acceptance": strings(brief.get("acceptance")),
                   "assumptions": strings(brief.get("assumptions")), "open_questions": strings(brief.get("open_questions"))}
    items = raw.get("items")
    if not isinstance(items, list) or not items:
        return {"brief": clean_brief, "items": [], "rationale": "", "manual_steps": []}, \
            problems + [{"path": "items", "message": "the plan needs at least one item"}]

    ids = [item.get("id") for item in items if isinstance(item, dict)]
    agent_items = sum(1 for item in items if isinstance(item, dict) and item.get("kind") in ("workflow", "chat"))
    clean_items = []
    for i, item in enumerate(items):
        path = f"items[{i}]"
        if not isinstance(item, dict):
            _problem(problems, path, "must be an object")
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id.strip() or ids.count(item_id) > 1:
            _problem(problems, f"{path}.id", "needs a unique id")
        kind = item.get("kind")
        if kind not in ITEM_KINDS:
            _problem(problems, f"{path}.kind", "must be one of " + ", ".join(ITEM_KINDS))
        prompt = item.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            _problem(problems, f"{path}.prompt", "needs a prompt")
        depends_on = item.get("depends_on") or []
        if not isinstance(depends_on, list):
            _problem(problems, f"{path}.depends_on", "must be a list of item ids")
            depends_on = []
        for dep in depends_on:
            if dep not in ids or dep == item_id:
                _problem(problems, f"{path}.depends_on", f"'{dep}' is not another item")
        clean = {"id": item_id, "title": str(item.get("title") or item_id or "").strip(), "kind": kind,
                 "depends_on": [d for d in depends_on if isinstance(d, str)], "prompt": (prompt or "").strip(),
                 "acceptance": strings(item.get("acceptance")),
                 "workflow": None, "temp_workflow": None, "temp_profiles": [], "lanes": None, "roles": {}, "chain": []}
        if kind in ("workflow", "chat"):
            clean["acceptance"] = strings(item.get("acceptance"))
            if not clean["acceptance"] and clean_brief["acceptance"] and agent_items > 1:
                _problem(problems, f"{path}.acceptance", "list the brief's done-when lines this item delivers")
        if kind == "workflow":
            if item.get("workflow"):
                _problem(problems, f"{path}.workflow", "plans never use saved workflows; build this item's "
                                                       "workflow in temp_workflow and set workflow to null")
            if item.get("lanes") is not None:
                _problem(problems, f"{path}.lanes", "lanes only trim saved workflows; leave steps out of "
                                                    "temp_workflow instead")
            graph_data = item.get("temp_workflow")
            if not isinstance(graph_data, dict):
                _problem(problems, f"{path}.temp_workflow", "build the workflow for this item: a graph of "
                                                            "agent and human nodes")
            else:
                if any(isinstance(n, dict) and n.get("kind") == "step" for n in graph_data.get("nodes") or []):
                    _problem(problems, f"{path}.temp_workflow.nodes", "fixed steps come only from the app's default workflows")
                # A placeholder name: the real temp-<hash> name may already be registered by an earlier task.
                proposal, errors = check_proposal(orch, "workflow", {
                    "workflow": {**graph_data, "name": "temp-plan-draft"},
                    "profiles": item.get("temp_profiles") or []})
                for error in errors:
                    if "will be used" not in error["message"]:
                        _problem(problems, f"{path}.temp_workflow.{error['path']}".rstrip("."), error["message"])
                if proposal:
                    graph = {k: v for k, v in proposal["workflow"].items() if k != "name"}
                    add_visual_review(graph)
                    clean["temp_workflow"] = graph
                    clean["temp_profiles"] = proposal["profiles"]
                    profiles = known_profiles(orch, [p for p in proposal["profiles"] if isinstance(p.get("name"), str) and p.get("backend")])
                    _team_rule(graph, profiles, f"{path}.temp_workflow", problems)
                    clean["roles"] = _role_settings(orch, item.get("roles"), profiles, f"{path}.roles", problems)
                    clean["chain"] = _chain(graph.get("nodes", []), profiles, clean["roles"], None)
        elif kind == "chat":
            roles = item.get("roles") or {}
            if not isinstance(roles, dict) or len(roles) > 1:
                _problem(problems, f"{path}.roles", "a chat item names at most one profile")
                roles = {}
            profile = next(iter(roles), DEFAULT_CHAT_PROFILE)
            if profile not in orch.roles:
                _problem(problems, f"{path}.roles", f"unknown profile '{profile}'")
            else:
                _team_rule({"nodes": [{"kind": "agent", "profile": profile}]}, orch.roles, f"{path}.roles", problems)
                clean["roles"] = _role_settings(orch, roles, orch.roles, f"{path}.roles", problems) or {profile: {}}
                clean["chain"] = _chain([{"id": "chat", "label": "Chat", "profile": profile}], orch.roles, clean["roles"], None)
        elif kind == "human":
            done_when = item.get("done_when") or "manual"
            if done_when not in DONE_WHEN:
                _problem(problems, f"{path}.done_when", "must be manual or design_folder")
            clean["done_when"] = done_when
            if done_when == "design_folder":
                slug = str(item.get("design") or "").strip().strip("/").removeprefix("design/")
                if not DESIGN_SLUG.match(slug):
                    _problem(problems, f"{path}.design", "name the design/<slug>/ folder this step creates (lowercase slug)")
                clean["design"] = slug
            clean["chain"] = [{"id": "you", "label": "You", "kind": "human"}]
        clean_items.append(clean)
    if not any(p["path"].startswith("items[") and p["path"].endswith(".depends_on") for p in problems):
        cycle = _cycle([item for item in clean_items if isinstance(item.get("id"), str)])
        if cycle:
            _problem(problems, "items", "dependencies form a cycle: " + " → ".join(cycle))
    plan = {"brief": clean_brief, "items": clean_items,
            "rationale": str(raw.get("rationale") or "").strip(), "manual_steps": strings(raw.get("manual_steps"))}
    return plan, problems


# ── Starting an item ────────────────────────────────────────────────────


def submission(plan: dict[str, Any], item: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """The (prompt, kind, settings) that start one validated plan item as a task."""
    brief = plan["brief"]
    lines = [item["prompt"]]
    criteria = list(item.get("acceptance") or [])
    if not criteria and sum(1 for entry in plan["items"] if entry.get("kind") != "human") == 1:
        criteria = list(brief.get("acceptance") or [])
    if criteria:
        lines += ["", "## Done when", *[f"- {line}" for line in criteria]]
    if brief.get("out_of_scope"):
        lines += ["", "## Out of scope", *[f"- {line}" for line in brief["out_of_scope"]]]
    if brief.get("assumptions"):
        lines += ["", "## Assumptions", *[f"- {line}" for line in brief["assumptions"]]]
    prompt = "\n".join(lines)
    plan_ref = {"title": brief["title"], "item": item["id"]}
    if item["kind"] == "chat":
        profile, values = next(iter(item["roles"].items()))
        return prompt, "agent", {"role": profile, **{k: v for k, v in values.items() if v}, "plan": plan_ref}
    settings: dict[str, Any] = {"plan": plan_ref, "variables": {}}
    if item["temp_workflow"] is not None:
        settings["graph"] = item["temp_workflow"]
        settings["temp_profiles"] = item["temp_profiles"]
    else:
        settings["workflow"] = item["workflow"]
    if item["lanes"]:
        settings["variables"]["lanes"] = item["lanes"]
    if item["roles"]:
        settings["role_settings"] = item["roles"]
    return prompt, "workflow", settings
