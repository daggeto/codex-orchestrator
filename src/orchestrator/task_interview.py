"""Task interview: a chat that ends in a brief and a proposed Orch plan.

Same pattern as the design interview (``design_interview.py``): the page sends the
whole conversation each turn, and each turn runs the ``task-interviewer``
profile's CLI once in the workspace checkout with read-only file tools, so it
answers from the code instead of asking.

Each turn the prompt carries the live Orch context: the runnable workflows with
their nodes and profiles, the agent profiles, the lanes vocabulary and the
design facts of the checkout. When the interviewer is done it appends one fenced
``task-plan`` JSON block. This module only extracts and shape-checks it; full
validation, temporary workflows and starting the plan come later.
"""
from __future__ import annotations

import asyncio
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from orchestrator.builder_assistant import AssistantError, TIMEOUT_SECONDS, _catalog, _clean_messages, _command, _reply_text, _run
from orchestrator.design_files import DESIGN_DIR, discover_design_files
from orchestrator.design_interview import CLAUDE_TOOLS, _design_system, _image_refs
from orchestrator.providers import get_provider
from orchestrator.workflows import lanes

ROLE = "task-interviewer"
FENCE = "task-plan"
_BLOCK = re.compile(r"^(`{3,}|~{3,})[ \t]*" + FENCE + r"[ \t]*\n(.*?)\n[ \t]*\1[ \t]*$", re.DOTALL | re.MULTILINE)
ITEM_KINDS = ("workflow", "chat", "human")

GUIDE = """## How Orch works
- A task runs either a workflow (a graph of agent, human and check steps) or a single agent chat session.
- Tasks usually run in their own git worktree and branch, so several tasks can run side by side.
- Agent steps run a profile: a provider CLI with a model, effort and sandbox. Implementers write code; reviewers, planners and advisors are read-only.
- Review edges loop: the reviewer approves or requests changes, and the author revises until approved or the revision limit is hit.
- Code review, approvals and automated checks always run. Only nodes marked run_if can be trimmed by lanes.
- Human steps pause the task for the developer: plan approval, acceptance, design approval.
- Design work: a design brief interview produces a brief; Claude Desktop (or a feature-designed task) turns it into a design/<slug>/ folder that feature tasks use as direction.

## Usage hints
- small-change: one implementer plus a combined review. Default for contained code changes and fixes.
- feature: UX brief, technical plan with approval, implementation, code review, UX evidence and acceptance. Default for UI features. With lanes ui false it becomes a backend feature workflow.
- feature-lite: feature without the separate planning loop; for medium UI changes with low risk.
- feature-designed: starts by having Claude Design design the screens from a prepared brief.
- feedback: for changes driven by a feedback item; rarely the right choice from this chat.
- A chat item (one agent session, no workflow) suits questions, investigations and tiny edits.
"""


def _workflow_nodes(name: str, wf, stored: dict[str, dict]) -> list[dict[str, Any]]:
    definition = stored.get(name)
    if definition:
        return [{key: value for key, value in (("id", n.get("id")), ("label", n.get("label")), ("kind", n.get("kind")),
                                               ("profile", n.get("profile")), ("run_if", n.get("run_if"))) if value}
                for n in definition.get("nodes", [])]
    return [{key: value for key, value in (("id", step.step_id), ("label", getattr(step, "name", None)),
                                           ("profile", getattr(step, "role", None))) if value}
            for step in wf.steps]


async def workflow_catalog(orch) -> list[dict[str, Any]]:
    """Runnable, user-facing workflows with their nodes and lane-able steps."""
    listing = await orch.workflow_defs.list()
    stored = {row["name"]: row["definition"] for row in listing["workflows"] if row.get("runnable")}
    catalog = []
    for name, wf in sorted(orch.workflows.items()):
        if wf.internal:
            continue
        catalog.append({"name": name, "description": wf.description, "publication": wf.publication_policy,
                        "design_input": wf.design_input, "design_stage": wf.design_stage,
                        "nodes": _workflow_nodes(name, wf, stored)})
    return catalog


def lanes_context() -> str:
    return (f"## Lanes\nAn item that runs a workflow may set lanes = {{\"ui\": true | false | null, \"mode\": "
            f"{' | '.join(lanes.MODES)}, \"reason\": \"why\"}}.\n"
            "- ui false skips nodes marked run_if ui (UX briefs, UX reviews, screenshots). null decides from the diff.\n"
            "- mode quick skips nodes marked run_if standard (architecture consults).\n"
            "- Lanes never skip code review, approvals or checks.\n"
            f"Seeded lane nodes per workflow: {json.dumps(lanes.LANE_NODES)}")


def design_context(system_path: str | None, designs: list[dict[str, Any]]) -> str:
    lines = ["## Design facts"]
    lines.append(f"- Design system: `{system_path}/`." if system_path else "- Design system: none.")
    ready = [d for d in designs if not d.get("error")]
    if ready:
        lines.append("- Design folders: " + "; ".join(f"`{d['label']}` ({d['name']}, {d['screens']} screens)" for d in ready[:10]))
    else:
        lines.append(f"- Design folders: none under `{DESIGN_DIR}/`.")
    return "\n".join(lines)


async def context(orch, checkout: Path, main_path: str | None) -> tuple[str, dict[str, Any]]:
    """The Orch context for one turn, as prompt text plus a summary for the page."""
    workflows = await workflow_catalog(orch)
    profiles = _catalog(orch)["profiles"]
    system, root = await _design_system(checkout, main_path)
    system_path = (str(root / system["path"]) if system["path"] != "." else str(root)) if system else None
    designs = await asyncio.to_thread(discover_design_files, checkout)
    text = "\n\n".join([
        GUIDE,
        "## Workflow catalog\n```json\n" + json.dumps(workflows, indent=1) + "\n```",
        "## Agent profiles\n```json\n" + json.dumps(profiles, indent=1) + "\n```",
        lanes_context(),
        design_context(system_path, designs),
    ])
    summary = {"workflows": [w["name"] for w in workflows], "design_system": system_path,
               "designs": [d["label"] for d in designs if not d.get("error")]}
    return text, summary


def split_plan(text: str) -> tuple[str, Any, str | None]:
    """Return (visible reply, parsed plan or None, parse error) from the agent's reply."""
    matches = list(_BLOCK.finditer(text))
    if not matches:
        return text.strip(), None, None
    last = matches[-1]
    visible = (text[:last.start()] + text[last.end():]).strip()
    try:
        return visible, json.loads(last.group(2)), None
    except ValueError as exc:
        return visible, None, f"The plan JSON could not be read: {exc}"


def check_plan(raw: Any, workflows: set[str]) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """Shape check of a proposed plan. Problems are reported, not fatal."""
    problems: list[dict[str, str]] = []
    if not isinstance(raw, dict):
        return None, [{"path": "", "message": "the plan is not a JSON object"}]
    brief = raw.get("brief")
    if not isinstance(brief, dict) or not isinstance(brief.get("title"), str) or not brief["title"].strip():
        problems.append({"path": "brief.title", "message": "the brief needs a title"})
    items = raw.get("items")
    if not isinstance(items, list) or not items:
        return raw, problems + [{"path": "items", "message": "the plan needs at least one item"}]
    ids = [item.get("id") for item in items if isinstance(item, dict)]
    for i, item in enumerate(items):
        path = f"items[{i}]"
        if not isinstance(item, dict):
            problems.append({"path": path, "message": "must be an object"})
            continue
        if not isinstance(item.get("id"), str) or ids.count(item["id"]) > 1:
            problems.append({"path": f"{path}.id", "message": "needs a unique id"})
        if item.get("kind") not in ITEM_KINDS:
            problems.append({"path": f"{path}.kind", "message": "must be one of " + ", ".join(ITEM_KINDS)})
        if item.get("kind") == "workflow" and item.get("workflow") not in workflows and not item.get("temp_workflow"):
            problems.append({"path": f"{path}.workflow", "message": f"unknown workflow '{item.get('workflow')}'"})
        if item.get("lanes") is not None:
            try:
                lanes.normalize({**item["lanes"], "decided_by": "agent"} if isinstance(item["lanes"], dict) else item["lanes"])
            except ValueError as exc:
                problems.append({"path": f"{path}.lanes", "message": str(exc)})
        for dep in item.get("depends_on") or []:
            if dep not in ids or dep == item.get("id"):
                problems.append({"path": f"{path}.depends_on", "message": f"'{dep}' is not another item"})
        if not isinstance(item.get("prompt"), str) or not item["prompt"].strip():
            problems.append({"path": f"{path}.prompt", "message": "needs a prompt"})
    return raw, problems


def _turn(message: dict[str, str], ref: dict[str, Any] | None, images: dict[str, dict[str, Any]]) -> str:
    text = f"{'Developer' if message['role'] == 'user' else 'Interviewer'}:\n{message['content']}"
    if not ref:
        return text
    lines = [f"- {images[aid]['filename']}: {images[aid]['path']}" if aid in images
             else "- (an image that is no longer available)" for aid in ref["attachment_ids"]]
    return text + "\n\nAttached images (open each one before answering):\n" + "\n".join(lines)


def _role(orch):
    role = orch.roles.get(ROLE)
    if role is None:
        raise AssistantError(f"The '{ROLE}' agent profile is missing; restore it on the Agents page")
    return role


async def chat(orch, workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    messages = _clean_messages(body.get("messages"))
    refs = _image_refs(body["messages"])
    workspace = await orch.store.workspace_record(workspace_id)
    if not workspace:
        raise LookupError("Workspace not found")
    images = await orch.attachments.resolve_drafts(workspace_id, [ref for ref in refs if ref])
    if refs[-1] and not all(aid in images for aid in refs[-1]["attachment_ids"]):
        raise ValueError("An attached image expired or was removed. Attach it again.")
    checkout = Path(workspace["path"])
    if not checkout.is_dir():
        raise ValueError(f"The checkout is not available: {checkout}")
    repository = await orch.store.one("SELECT name, main_path FROM repositories WHERE repository_id=?", (workspace["repository_id"],))
    role = _role(orch)
    provider = role.backend
    get_provider(provider)
    orch_context, summary = await context(orch, checkout, repository["main_path"] if repository else None)
    transcript = "\n\n".join(_turn(m, ref, images) for m, ref in zip(messages, refs)) + "\n\nInterviewer:"
    prompt = (f"Working directory: {checkout}\nRepository: {repository['name'] if repository else checkout.name}\n"
              f"Branch: {workspace.get('branch') or 'unknown'} ({workspace.get('kind') or 'checkout'})\n\n"
              + orch_context + "\n\n## Conversation\n\n" + transcript)
    with tempfile.TemporaryDirectory(prefix="orch-interview-") as scratch:
        out = Path(scratch) / "reply.md"
        cmd = _command(provider, role.model, role.effort, role.system_prompt, prompt, out,
                       tools=CLAUDE_TOOLS if provider == "claude" else "", images=[row["path"] for row in images.values()])
        try:
            code, stdout, stderr = await _run(cmd, str(checkout))
        except FileNotFoundError:
            raise AssistantError(f"The {provider} CLI is not installed or not on PATH") from None
        except asyncio.TimeoutError:
            raise AssistantError(f"The interviewer did not answer within {TIMEOUT_SECONDS} seconds") from None
        text = _reply_text(provider, code, stdout, stderr, out)
    visible, raw, parse_error = split_plan(text)
    plan, problems = (None, [])
    if raw is not None:
        plan, problems = check_plan(raw, set(summary["workflows"]))
    if parse_error:
        problems.append({"path": "", "message": parse_error})
    return {"reply": visible or "Here is the plan.", "plan": plan, "problems": problems, "context": summary}
