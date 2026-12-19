"""Workflows the task interviewer built, and the developer's good/bad votes on them.

Every plan item runs a workflow the interviewer composed for it (a temporary
``temp-<hash>`` graph, see ``workflows/task_plan.py``). When such an item starts,
``record`` keeps the graph, its profiles and model/effort choices, keyed by that
name, so the same graph reused later is one entry. Tasks link back through
``tasks.settings_json $.workflow``.

The developer marks entries good or bad on the Interview workflows page.
``examples`` feeds the voted ones back into the interviewer's prompt, so it
copies what worked and avoids what did not.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from orchestrator.state.models import now

VOTES = ("good", "bad")
PROMPT_EXCERPT = 2000
EXAMPLES_PER_VOTE = 4


async def record(orch, plan: dict[str, Any], item: dict[str, Any], task: dict[str, Any]) -> None:
    """Keep the workflow a started plan item runs. Chat and human items are not workflows.

    Never fails the start: a recording problem is logged and the task runs anyway."""
    try:
        await _record(orch, plan, item, task)
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("Could not record the interview workflow of task %s", task.get("task_id"))


async def _record(orch, plan: dict[str, Any], item: dict[str, Any], task: dict[str, Any]) -> None:
    stored = await orch.store.task(task["task_id"]) if task.get("task_id") else None
    settings = (stored or task).get("settings") or {}
    name = settings.get("workflow")
    if not item.get("temp_workflow") or not isinstance(name, str):
        return
    stamp = now()
    brief = plan.get("brief") or {}
    await orch.store.write(
        "INSERT INTO interview_workflows (workflow_name,title,plan_title,prompt,rationale,graph_json,profiles_json,"
        "roles_json,chain_json,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(workflow_name) DO UPDATE SET roles_json=excluded.roles_json, chain_json=excluded.chain_json, "
        "updated_at=excluded.updated_at",
        (name, item.get("title") or item.get("id") or name, brief.get("title") or "",
         (item.get("prompt") or "")[:PROMPT_EXCERPT], plan.get("rationale") or "",
         json.dumps(item["temp_workflow"]), json.dumps(item.get("temp_profiles") or []),
         json.dumps(item.get("roles") or {}), json.dumps(item.get("chain") or []), stamp, stamp))


async def _runs(orch, name: str) -> list[dict[str, Any]]:
    from orchestrator.audit import summarize_usage
    tasks = await orch.store.rows(
        "SELECT task_id, title, status, phase, created_at, completed_at FROM tasks "
        "WHERE json_extract(settings_json, '$.workflow')=? ORDER BY created_at DESC", (name,))
    for task in tasks:
        run = await orch.store.one(
            "SELECT state_json FROM workflow_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1", (task["task_id"],))
        state = (run or {}).get("state") or {}
        variables = (state.get("final_variables") or state.get("variables")
                     or (state.get("checkpoint") or {}).get("variables") or {})
        total = summarize_usage(variables.get("_usage"))["total"]
        task["usage"] = {"cost_usd": total["cost_usd"], "estimated": total["estimated"],
                         "agent_minutes": round(total["duration_ms"] / 60000, 1),
                         "input_tokens": total["input_tokens"], "output_tokens": total["output_tokens"]}
    return tasks


async def list_all(orch) -> list[dict[str, Any]]:
    rows = await orch.store.rows("SELECT * FROM interview_workflows ORDER BY created_at DESC")
    for row in rows:
        row["tasks"] = await _runs(orch, row["workflow_name"])
    return rows


async def vote(orch, name: str, value: Any, note: Any = "") -> dict[str, Any]:
    """Mark an entry good or bad (``None`` clears the vote), with an optional note."""
    if value is not None and value not in VOTES:
        raise ValueError("vote must be good, bad or null")
    if note is not None and not isinstance(note, str):
        raise ValueError("note must be a string")
    note = (note or "").strip()[:2000]
    changed = await orch.store.write(
        "UPDATE interview_workflows SET vote=?, vote_note=?, voted_at=?, updated_at=? WHERE workflow_name=?",
        (value, note, now() if value else None, now(), name))
    if not changed:
        raise LookupError("No interview workflow with this name")
    row = await orch.store.one("SELECT * FROM interview_workflows WHERE workflow_name=?", (name,))
    row["tasks"] = await _runs(orch, name)
    return row


def _shape(graph: dict[str, Any], roles: dict[str, Any], profiles: list[dict[str, Any]]) -> str:
    """One line per node and edge: enough to copy or avoid a design, without the full prompts."""
    temp = {p.get("name"): p for p in profiles}
    lines = []
    for node in graph.get("nodes") or []:
        profile = node.get("profile")
        choice = {**({k: temp[profile].get(k) for k in ("backend", "model", "effort")} if profile in temp else {}),
                  **(roles.get(profile) or {}), **({"effort": node["effort"]} if node.get("effort") else {})}
        detail = ", ".join(f"{k} {v}" for k, v in choice.items() if v)
        lines.append(f"  - {node.get('id')} ({node.get('kind') or 'agent'}"
                     f"{', ' + profile if profile else ''}{', ' + detail if detail else ''})")
    for edge in graph.get("edges") or []:
        lines.append(f"  - {edge.get('from')} -{edge.get('relation') or 'handoff'}/{edge.get('condition') or '*'}-> {edge.get('to')}")
    return "\n".join(lines)


async def examples(orch) -> str:
    """Prompt text with the developer's latest good and bad examples, or an empty string."""
    sections = []
    for value, heading in (("good", "Good examples (copy what made them work)"),
                           ("bad", "Bad examples (avoid what went wrong)")):
        rows = await orch.store.rows(
            "SELECT * FROM interview_workflows WHERE vote=? ORDER BY voted_at DESC LIMIT ?", (value, EXAMPLES_PER_VOTE))
        if not rows:
            continue
        parts = [f"### {heading}"]
        for row in rows:
            runs = await _runs(orch, row["workflow_name"])
            outcome = "; ".join(f"{t['status']}, ${t['usage']['cost_usd']:.2f}, {t['usage']['agent_minutes']} agent min"
                                for t in runs[:3]) or "not run yet"
            parts.append(f"- {row['title']} ({row['plan_title'] or 'single task'}). Developer note: "
                         f"{row['vote_note'] or 'none'}. Runs: {outcome}.\n"
                         + _shape(row["graph"], row["roles"] or {}, row["profiles"] or []))
        sections.append("\n".join(parts))
    if not sections:
        return ""
    return "## Workflows you built before, as the developer rated them\n" + "\n\n".join(sections)
