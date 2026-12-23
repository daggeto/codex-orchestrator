"""Headless planning assistant for the agent profile and workflow builders.

The web builder sends the whole conversation each turn, so the assistant is
stateless. It runs the chosen provider's CLI once per turn with no tools, in an
empty temporary directory, and answers in Markdown. When the plan is concrete it
appends one fenced ``builder-proposal`` JSON block. The server validates that
proposal against the same rules the save endpoints use, and the browser only
fills the form after the user applies it.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import tempfile
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from typing import Any

from orchestrator.profiles import role_from_config
from orchestrator.protocol.envelope import STATUSES
from orchestrator.providers import all_providers, get_provider
from orchestrator.workflows.graph import RELATIONS, parse_graph, validate_graph

FENCE = "builder-proposal"
_BLOCK = re.compile(r"```[ \t]*" + FENCE + r"[ \t]*\n(.*?)\n[ \t]*```", re.DOTALL)
KINDS = ("profile", "workflow")
TIMEOUT_SECONDS = 600
MAX_MESSAGES = 40
MAX_CHARS = 60_000


class AssistantError(Exception):
    pass


def _catalog(orch) -> dict[str, Any]:
    providers = [{
        "id": p.id, "name": p.display_name, "available": p.available(),
        "models": [m["id"] for m in p.list_models()],
        "effort_levels": list(p.capabilities.reasoning_effort_levels),
        "sandbox_modes": list(p.capabilities.sandbox_modes),
        "approval_modes": list(p.capabilities.approval_modes),
    } for p in all_providers()]
    profiles = [{"name": name, "provider": role.backend, "model": role.model, "effort": role.effort,
                 "sandbox": role.sandbox, "description": role.description}
                for name, role in sorted(orch.roles.items())]
    return {"providers": providers, "profiles": profiles}


def system_prompt(orch, kind: str, fixed_definition: dict | None = None) -> str:
    if fixed_definition is not None:
        editable = {key: fixed_definition[key] for key in ('description', 'max_iterations')}
        editable['nodes'] = [{'id': n['id'], 'position': n.get('position', {})} for n in fixed_definition['nodes']]
        return f"""You are the workflow builder assistant. This saved workflow has fixed steps and settings.
Be brief. Help edit only the description, step limit (integer 1–500), and existing card positions.
Do not propose profiles, new steps, instructions, roles, labels, connections, settings or renames.
Explain that structural changes need a new ordinary workflow when requested.
End an editable proposal with one fenced {FENCE} JSON block containing:
{{"workflow": {{"description": "...", "max_iterations": 40, "nodes": [{{"id": "existing-id", "position": {{"x": 40, "y": 40}}}}]}}}}
Every field is optional. Include only changes the user requested; nodes lists only moved existing cards.
Do not include other workflow fields or profiles. Applying fills the form; never claim it saved.
Current editable values: {json.dumps(editable)}
"""
    catalog = json.dumps(_catalog(orch), indent=1)
    focus = ("You are helping the user design ONE agent profile."
             if kind == "profile" else
             "You are helping the user design ONE workflow: a graph of agents, plus any new agent profiles it needs.")
    return f"""You are the planning assistant inside a local multi-agent orchestrator's builder UI.
{focus}

How to work:
- Talk like a thoughtful senior engineer. Be brief. Use short Markdown.
- Ask at most 2-3 focused questions per turn when key facts are missing (goal, repo type, risk tolerance, which model).
- Once you understand enough, propose a concrete design and explain the key choices in a few bullets.
- Whenever you propose or revise a design, end your reply with exactly one fenced block tagged {FENCE} holding JSON. The user reviews it and clicks Apply to fill the form. Always send the complete design, not a diff.
- Never claim anything was saved. You have no tools and cannot see the user's files.

Agent profile JSON (fields of a profile):
{{"name": "lowercase-slug", "backend": "<provider id>", "description": "one line", "system_prompt": "the agent's standing instructions",
  "model": "<model id or null for provider default>", "effort": "<effort level or null>",
  "sandbox": "read-only | workspace-write | danger-full-access", "approval_policy": "<approval mode>",
  "max_turn_seconds": 0, "tags": ["..."]}}
Rules: name matches ^[a-z0-9][a-z0-9-]{{0,63}}$. Use only models, effort levels, sandbox and approval modes listed for the chosen provider.
Prefer read-only for reviewers/planners/advisors, workspace-write for implementers. Never pick danger-full-access unless the user asks.
Write system_prompt as clear second-person instructions: responsibilities, how to work, what "done" means, what to avoid.

Workflow JSON:
{{"name": "lowercase-slug", "description": "shown in the task composer", "entry": "<first node id>", "max_iterations": 40, "prepare_worktree": true,
  "nodes": [{{"id": "slug", "label": "Planner", "kind": "agent | human", "profile": "<profile name, null for human>", "instructions": "what this node does in this workflow", "outputs": ["snake_case_key"], "allowed_statuses": []}}],
  "edges": [{{"from": "node-id", "to": "node-id", "relation": "handoff | review | consult", "condition": "*", "note": "why they are connected"}}]}}
Relations: handoff = target continues from the source's result (condition "*" or a status the source can return);
review = target judges the source, "approved" continues along the reviewer's own handoffs, "changes_requested" loops back to the source;
consult = before the source works, the target gives read-only advice.
"human" nodes ask the user a question; their instructions are the question. A human node can be a review target: the user approves or writes the changes they want.
Statuses: {", ".join(STATUSES)}. Relations allowed: {", ".join(RELATIONS)}.
Instructions may use {{{{task}}}}, {{{{cwd}}}}, {{{{<node>.summary}}}}, {{{{<node>.outputs.<key>}}}}, {{{{<node>.status}}}}.
Every node needs instructions. Every agent node needs a profile that exists or that you include in "profiles".
Reuse existing profiles when they fit. Keep workflows small (2-6 nodes) unless asked.

Proposal block shapes:
- Profile builder: {{"profile": {{...profile...}}}}
- Workflow builder: {{"workflow": {{...workflow...}}, "profiles": [{{...new profile...}}]}}  ("profiles" lists only NEW profiles)

Available providers and existing profiles:
{catalog}
"""


def _transcript(messages: list[dict[str, str]], draft: Any) -> str:
    parts = []
    if draft:
        parts.append("Current state of the form (may be empty or partial):\n```json\n"
                     + json.dumps(draft, indent=1)[:12_000] + "\n```")
    for m in messages:
        who = "User" if m["role"] == "user" else "Assistant"
        parts.append(f"{who}:\n{m['content']}")
    parts.append("Assistant:")
    return "\n\n".join(parts)


def _clean_messages(raw: Any) -> list[dict[str, str]]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("messages must be a non-empty list")
    messages = []
    for item in raw[-MAX_MESSAGES:]:
        if not isinstance(item, dict) or item.get("role") not in ("user", "assistant") \
                or not isinstance(item.get("content"), str):
            raise ValueError("each message needs a role (user or assistant) and text content")
        messages.append({"role": item["role"], "content": item["content"][:MAX_CHARS]})
    if messages[-1]["role"] != "user":
        raise ValueError("the last message must come from the user")
    return messages


def image_read_settings(paths: list[str]) -> str:
    """Claude settings that allow reading exactly these files outside the checkout."""
    return json.dumps({"permissions": {"allow": [
        "Read(/" + "".join(("\\" + char) if char in "\\*?[]!" else char for char in path) + ")" for path in paths]}})


def _command(provider: str, model: str | None, effort: str | None, system: str, prompt: str, out: Path,
             tools: str = "", images: list[str] | None = None) -> list[str]:
    """One headless CLI turn. ``tools`` lists Claude's read tools; empty means none.

    ``images`` are absolute paths outside the checkout. Claude gets Read
    permission for exactly those files (the prompt asks it to open them); Codex
    attaches them to the prompt. Codex always runs read-only in the process's
    working directory."""
    images = images or []
    if provider == "claude":
        binary = shutil.which("claude") or "claude"
        # --bare ignores the OAuth/keychain login, so use it only with an API key.
        bare = ["--bare"] if os.environ.get("ANTHROPIC_API_KEY") else []
        cmd = [binary, *bare, "--print", "--output-format", "json", "--no-session-persistence",
               "--tools", tools, "--system-prompt", system]
        if tools:
            cmd += ["--allowedTools", tools]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["--effort", effort]
        if images:
            # Same exact-file rule format the Claude agent uses for task attachments.
            cmd += ["--settings", image_read_settings(images)]
        return cmd + [prompt]
    if provider == "codex":
        binary = shutil.which("codex") or "codex"
        cmd = [binary, "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
               "--color", "never", "-o", str(out)]
        if model:
            cmd += ["-m", model]
        if effort:
            cmd += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        for path in images:
            cmd += ["-i", path]
        # codex exec has no system prompt flag; the instructions lead the prompt.
        # "--" stops the multi-value --image option from taking the prompt.
        return cmd + ["--", f"<instructions>\n{system}\n</instructions>\n\n{prompt}"]
    raise AssistantError(f"The assistant does not support provider '{provider}' yet")


async def _run(cmd: list[str], cwd: str, timeout: float = TIMEOUT_SECONDS) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, start_new_session=True,
        env={**os.environ, "NO_COLOR": "1"})
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, stdout.decode(errors="replace"), stderr.decode(errors="replace")


def _reply_text(provider: str, code: int, stdout: str, stderr: str, out: Path) -> str:
    if provider == "claude":
        try:
            data = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
        except ValueError:
            data = {}
        if data.get("is_error") or code:
            raise AssistantError((data.get("result") or stderr or stdout or "Claude exited with an error").strip()[-800:])
        return str(data.get("result") or "").strip()
    text = out.read_text(errors="replace").strip() if out.exists() else ""
    if code or not text:
        raise AssistantError((stderr or stdout or "Codex exited without a reply").strip()[-800:])
    return text


def _validate_profile(orch, raw: Any, path: str, problems: list[dict[str, str]]) -> dict | None:
    try:
        if not isinstance(raw, dict):
            raise ValueError("must be an object")
        return asdict(role_from_config(raw, new=True))
    except (TypeError, ValueError) as exc:
        problems.append({"path": path, "message": str(exc)})
        return raw if isinstance(raw, dict) else None


def check_proposal(orch, kind: str, proposal: Any, editing: str | None = None,
                   fixed_definition: dict | None = None) -> tuple[dict | None, list[dict[str, str]]]:
    """Normalize proposals; incompatible fixed edits produce no applicable card."""
    problems: list[dict[str, str]] = []
    if not isinstance(proposal, dict):
        return None, [{"path": "", "message": "the proposal is not a JSON object"}]
    if kind == "profile":
        profile = _validate_profile(orch, proposal.get("profile"), "profile", problems)
        if profile and profile.get("name") in orch.roles and profile.get("name") != editing:
            problems.append({"path": "profile.name", "message": f"a profile named '{profile['name']}' already exists"})
        return ({"profile": profile} if profile else None), problems
    if fixed_definition is not None:
        raw = proposal.get('workflow')
        message = 'Fixed workflows accept only description, step limit and existing card positions; no profiles or structural changes.'
        if proposal.get('profiles') or not isinstance(raw, dict) or set(raw) - {'description', 'max_iterations', 'nodes'}:
            return None, [{'path': 'workflow', 'message': message}]
        data = deepcopy(fixed_definition)
        for key in ('description', 'max_iterations'):
            if key in raw:
                data[key] = raw[key]
        if 'description' in raw and not isinstance(raw['description'], str):
            return None, [{'path': 'workflow.description', 'message': 'must be a string'}]
        moved = raw.get('nodes', [])
        if not isinstance(moved, list):
            return None, [{'path': 'workflow.nodes', 'message': message}]
        nodes = {n['id']: n for n in data['nodes']}
        seen = set()
        for i, patch in enumerate(moved):
            if (not isinstance(patch, dict) or set(patch) - {'id', 'position'}
                    or not isinstance(patch.get('id'), str) or patch['id'] not in nodes or patch['id'] in seen):
                return None, [{'path': f'workflow.nodes[{i}]', 'message': message}]
            seen.add(patch['id'])
            position = patch.get('position')
            if (not isinstance(position, dict) or set(position) - {'x', 'y'}
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in position.values())):
                return None, [{'path': f'workflow.nodes[{i}].position', 'message': 'use finite x and y coordinates'}]
            nodes[patch['id']]['position'] = position
        graph, errors = parse_graph(data)
        if errors:
            return None, errors
        errors = validate_graph(graph, orch.roles)
        return {'workflow': graph.to_dict(), 'profiles': []}, errors
    new_profiles = []
    for i, raw in enumerate(proposal.get("profiles") or []):
        profile = _validate_profile(orch, raw, f"profiles[{i}]", problems)
        if profile:
            if profile.get("name") in orch.roles:
                problems.append({"path": f"profiles[{i}].name",
                                 "message": f"'{profile['name']}' already exists; the existing profile will be used"})
                continue
            new_profiles.append(profile)
    graph, errors = parse_graph(proposal.get("workflow"))
    if graph is None:
        return None, problems + errors
    for i, edge in enumerate(graph.edges):
        edge.id = edge.id or f"e{i + 1}"
    known = {**orch.roles, **{p["name"]: p for p in new_profiles if isinstance(p.get("name"), str)}}
    if not errors:
        errors = validate_graph(graph, known, set(orch.workflows) - set(orch.workflow_defs._compiled))
    return {"workflow": graph.to_dict(), "profiles": new_profiles}, problems + errors


def split_reply(text: str) -> tuple[str, Any, str | None]:
    """Return (visible text, parsed proposal or None, parse error)."""
    matches = list(_BLOCK.finditer(text))
    if not matches:
        return text, None, None
    last = matches[-1]
    visible = (text[:last.start()] + text[last.end():]).strip()
    try:
        return visible, json.loads(last.group(1)), None
    except ValueError as exc:
        return visible, None, f"The proposal JSON could not be read: {exc}"


async def chat(orch, body: dict[str, Any]) -> dict[str, Any]:
    kind = body.get("kind")
    if kind not in KINDS:
        raise ValueError("kind must be 'profile' or 'workflow'")
    messages = _clean_messages(body.get("messages"))
    provider = body.get("provider")
    if not isinstance(provider, str):
        raise ValueError("provider is required")
    get_provider(provider)  # raises for unknown providers
    model = body.get("model") or None
    effort = body.get("effort") or None
    for key, value in (("model", model), ("effort", effort)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
    editing = body.get('editing') if isinstance(body.get('editing'), str) else None
    fixed_definition = None
    if kind == 'workflow' and editing:
        try:
            stored = await orch.workflow_defs.get(editing)
        except LookupError:
            stored = None
        if stored and any(n.get('kind') == 'step' for n in stored['definition'].get('nodes', [])):
            fixed_definition = stored['definition']
            if isinstance(body.get('draft'), dict):
                fixed_definition = orch.workflow_defs.merge_fixed(fixed_definition, body['draft'])
    system = system_prompt(orch, kind, fixed_definition)
    prompt = _transcript(messages, None if fixed_definition is not None else body.get('draft'))
    with tempfile.TemporaryDirectory(prefix="orch-builder-") as cwd:
        out = Path(cwd) / "reply.md"
        try:
            code, stdout, stderr = await _run(_command(provider, model, effort, system, prompt, out), cwd)
        except FileNotFoundError:
            raise AssistantError(f"The {provider} CLI is not installed or not on PATH") from None
        except asyncio.TimeoutError:
            raise AssistantError(f"The assistant did not answer within {TIMEOUT_SECONDS} seconds") from None
        text = _reply_text(provider, code, stdout, stderr, out)
    visible, raw, parse_error = split_reply(text)
    proposal, problems = (None, [])
    if raw is not None:
        proposal, problems = check_proposal(orch, kind, raw, editing, fixed_definition)
    if parse_error:
        problems.append({"path": "", "message": parse_error})
    return {"reply": visible or "Here is the proposal.", "proposal": proposal, "problems": problems}
