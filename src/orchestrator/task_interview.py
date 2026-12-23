"""Task interview: a chat that ends in a brief and a proposed Orch plan.

Same pattern as the design interview (``design_interview.py``): the page sends the
whole conversation each turn, and each turn runs the ``task-interviewer``
profile's CLI once in the workspace checkout with read-only file tools, so it
answers from the code instead of asking.

Each turn the prompt carries the live Orch context: how to build a workflow
graph, the agent profiles with the team rule (Codex for mechanical work, Claude
for thinking), the developer's good and bad rated workflows
(``interview_workflows.py``) and the design facts of the checkout. The
interviewer never picks a saved workflow; it builds one per item. When the interviewer is done it appends one fenced
``task-plan`` JSON block. With a ``mission_id`` the interviewer revises that
mission's plan instead (``missions.replan`` applies it). This module extracts it; ``workflows/task_plan.py``
validates it, and ``api/interview.py`` starts its items.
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
from orchestrator.workflows.task_plan import validate_plan

ROLE = "task-interviewer"
FENCE = "task-plan"
_BLOCK = re.compile(r"^(`{3,}|~{3,})[ \t]*" + FENCE + r"[ \t]*\n(.*?)\n[ \t]*\1[ \t]*$", re.DOTALL | re.MULTILINE)

GUIDE = """## How Orch works
- A task runs either a workflow (a graph of agent and human nodes) or a single agent chat session.
- Tasks usually run in their own git worktree and branch, so several tasks can run side by side.
- Agent nodes run a profile: a provider CLI with a model, effort and sandbox. Writing profiles change the checkout; read-only profiles plan, review and advise.
- Review edges loop: the reviewer approves or requests changes, and the author revises until approved or the revision limit is hit.
- Human nodes pause the task for the developer (plan approval, acceptance).
- A plan with several items runs as a mission of linked tasks. Items that wait for nothing start at once, each in its own worktree. An item unlocks when everything in its depends_on is done (a workflow after it finishes, a chat when completed, a human step when marked done or its named design/<slug>/ folder is complete). It then branches from its first upstream item's branch, so list the item whose code it builds on first. A design folder from an upstream human step is passed to nodes whose instructions use {{design_file}}.
- A capture node is the one visual check: QA screenshots the changed screens (and the matching design screens, when the node names them) and hands the images to the next node. It is skipped on its own when the diff touches no UI files. Source review, typecheck and tests cannot see layout; a stale CSS rule once shifted a whole lane column and every check passed.

## What steps cost (measured on a real mission, Dec 2026)
- Claude steps at high effort: about 0.5 to 1M input tokens, $0.5 to $2 and 3 to 8 minutes each, every time they run.
- A UX brief on a backend task, or on top of a ready hand-made design, added cost and found nothing new.
- A separate technical plan found one real gap in a fully specified backend task; a plan approval then paused for the developer.
- Each review round on a working change mostly reported minor edge cases; the second and third rounds were nits.
- A checks agent ran 5 times on one task (about 5M tokens); each run re-prepared dependencies.
- The implementer itself took about 4 minutes. Everything around it is what makes a task slow.

## What went wrong with design folders (measured, Dec 2026)
- A build told to "read every screen" in a 33-screen design folder (2.4 MB of HTML) drifted far from the design.
  To fit the HTML, the implementer stripped every <style> block and tag and read only the visible copy, and the
  reviewer did the same. Both saw copy and states but no sizes, spacing or layout rules. Reviews approved full-width
  text buttons, overlapping blocks and a lane under the wrong column. Capture was down, so no check saw it.
- The follow-up named 3 screen files and their CSS classes for 5 concrete problems, with measurable done checks.
  Both agents read the CSS rules, the reviewer found 9 real gaps, and it matched in 2 rounds and 7 steps.

## What went wrong with a research plan (Dec 2026)
- A "vocal stem to MIDI" mission planned a tool bake-off, a multi-hour manual run, a UI design and a backend with
  presets, ratings and suggestions, all fully specified up front. Review found it off the project's own roadmap
  (the repo's plan said that stage comes later, and a smaller step served the real goal), scored only by proxy
  metrics with no ground truth, gated by nothing before hours of CPU, duplicating an existing cleanup pipeline,
  and ending with ratings nobody could give and nothing the developer could try.
- Read the roadmap first, score research against ground truth, gate expensive runs, leave result-dependent steps
  to a replan, and end with something visible.
"""


BUILD_WORKFLOW = """## Build the workflow for every workflow item
You never use saved workflows. For each item that runs a workflow, set "workflow" to null and put the graph you
designed for that item in "temp_workflow". You decide which nodes run, in what order, which profile fills each one,
and the model and effort each uses.
{"description": "one line", "entry": "<first node id>", "max_iterations": 30, "prepare_worktree": true,
 "nodes": [{"id": "slug", "label": "Implement", "kind": "agent | human", "profile": "<profile name, null for human>",
            "effort": "<optional per-node effort>",
            "instructions": "what this node does; may use {{task}}, {{cwd}}, {{task_baseline}}, {{design_file}}, {{<node>.summary}}, {{<node>.outputs.<key>}}",
            "outputs": [], "allowed_statuses": []}],
 "edges": [{"from": "node-id", "to": "node-id", "relation": "handoff | review | consult", "condition": "*", "note": "why", "max_rounds": 2}]}
- handoff: the target continues from the source's result (condition: a status such as done, or * for any success).
  review: "from" is the author and "to" is the reviewer, for example {"from": "implement", "to": "review", "relation": "review"}.
  The reviewer approves or sends changes back to the author; max_rounds caps the rounds (default 3).
  consult: before the source works, the target gives read-only advice.
- Node kinds are agent, human and capture. A capture node takes no profile (QA runs it) and its "instructions"
  say what to screenshot. It needs a handoff edge (condition "*") to the node that judges the images, and that
  reviewer is told how to compare them automatically.
- Orch runs the repository's Playwright tests itself after every step that changes UI files, sends failures back to
  that step and gives the reviewer new and changed screenshots. Never plan a node for that. Name the screens and
  states the tests must cover in the implement instructions. Use the capture node below only when the item builds
  from a design folder, because only it renders the design next to the app.
- Cheap visual check: when an item changes what a screen looks like (layout, a new or redesigned screen or
  component, anything built from a design folder), put one capture node between implement and the review:
  implement -> capture (handoff, done), capture -> review (handoff, *), and keep the review edge as
  implement -> review (relation review, with max_rounds), author to reviewer. Never point an edge from the review
  back to implement: requested changes return on their own, and a done or approved result that leads back upstream
  loops forever. Keep it cheap: name at most 3 screens or states, 1 or 2 widths (the design's viewport, plus 768 when
  the item has tablet rules), light theme unless the item is about themes. With a design folder, name the matching
  design screen files (design/<slug>/screens/<id>.html, or {{design_file}}/screens/<id>.html for an upstream design
  step) so QA renders them at the same widths for side-by-side comparison.
  Skip it only for trivial visual changes: copy or label edits, an icon swap, one colour or spacing value, logic in
  UI files with no layout change, and all backend work. Say in the rationale why you added or skipped it.
- With a design folder, the screens and design.json decisions are the spec. Do not restate layout, control order or
  copy in the prompt in your own words; point to the screen files. When the developer wants something that differs
  from the screens, write it in the prompt as an explicit override ("Override: ... instead of the screen"), and tell
  the implementer that the screens win everywhere else.
- Design screens are read as source, never as text. Before writing a prompt, read the folder's design.json and the
  screens the item touches yourself, and map each part of the work to its screen files and the CSS classes that
  define it (for example "timing row: screens/lyrics-timing-whole.html, .tmb and .ib.mini"). Never write "read
  every screen" or "follow the design folder" without that map. In the implement and review node instructions,
  say: open each named screen's HTML, read its <style> rules and markup, and copy sizes, spacing, type and borders
  using the design-system tokens. Do not strip CSS or tags, and do not judge a screen from its visible text.
- Keep each item to a design surface an agent can read in full: about 8 screens. A larger folder becomes several
  items, one per surface (for example search panel, timing mode, alignment states), chained with depends_on, and
  each one names its own screens.
- With a design, acceptance has measurable visual checks taken from the screens' CSS ("at 1440px the lane's left
  and right edges match the ruler", "the timing row is 44px tall with 32px icon buttons"), not "matches the design".
- The reviewer of design work compares the named screens' CSS values with the changed CSS and markup, not only
  copy and states. Without screenshots it reports every size, spacing or layout difference it finds in source.
- Capture runs the app in a throwaway checkout inside the agent sandbox, never against the developer's own data.
  Before a task with a capture node starts, Orch checks once that the app starts there and lists the data it
  shows (a mock or demo mode). So in capture instructions:
  - Name screens and states by route and action, and only data that exists in that mode (read the repository's
    mock or demo data yourself). Never name a record that only exists in the developer's library; when the item
    needs one, say "the demo song" and put the real-data check in a human step or acceptance.
  - Never use design class names as selectors or measurement targets: the app's classes differ (CSS modules rename
    them). Tell the implementer to add a data-testid to every element a done check measures (the lane, its label,
    the chip, the editor's left column) and list those test ids in the capture instructions.
  - Content inside a scrolling panel (a lane list, a timeline) needs an element screenshot of that element, not a
    full-page shot; say which element.
- A visual item's review needs 3 or more rounds (max_rounds 3): the first round with real screenshots usually
  finds layout problems the source review missed. Two rounds paused a real task for the developer.
- Every done check must be decidable by an agent from screenshots, measurements or source. "Drops to a plausible
  number" is not: give the number or range, or make it a human step. A count that went from 88 to 0 under the
  item's own rule stopped a review because nobody could say whether 0 was plausible.
- Never put "restart the Orch backend first" or similar setup in prose. Orch refuses to start an item while the
  backend runs older code or an agent login is missing, and says why on the item.
- Team rule, always: Codex for mechanical work, Claude for thinking. A profile that writes to the checkout
  (implementing, running checks) must be a codex profile. A read-only profile (planning, reviewing, advising)
  must be a claude profile. The profile list marks which profiles follow the rule.
- Speed first. The usual shape is implement (codex) then one review (claude) with max_rounds 1 or 2. Add a plan
  node, a checks node, an advisor or a human approval only when this item needs it, and say why in the rationale.
- Choose model and effort per node: low or medium effort for routine work, high only where a mistake is costly.
  Set effort on the node, or "roles": {"<profile>": {"model": "...", "effort": "..."}} for every node of that profile.
- Instructions must stand alone: say what to read, what to change, what to return, and that implementers commit.
- Reuse listed profiles. Only when none fits, add "temp_profiles": [{"name": "slug", "backend": "claude | codex",
  "description": "...", "system_prompt": "...", "model": null, "effort": null, "sandbox": "read-only | workspace-write",
  "approval_policy": "never"}]. Writing temp profiles use codex, read-only ones claude."""


def profiles_context(orch) -> str:
    from orchestrator.workflows.task_plan import expected_backend
    catalog = _catalog(orch)
    profiles = []
    for entry in catalog["profiles"]:
        role = orch.roles[entry["name"]]
        wanted = expected_backend(role)
        profiles.append({**entry, "work": "mechanical" if wanted == "codex" else "thinking",
                         "follows_team_rule": role.backend == wanted})
    providers = [{key: p[key] for key in ("id", "available", "models", "effort_levels")} for p in catalog["providers"]]
    return ("## Agent profiles\nUse only profiles with follows_team_rule true.\n```json\n" + json.dumps(profiles, indent=1)
            + "\n```\n\n## Providers\n```json\n" + json.dumps(providers, indent=1) + "\n```")


def design_context(system_path: str | None, designs: list[dict[str, Any]]) -> str:
    lines = ["## Design facts"]
    lines.append(f"- Design system: `{system_path}/`." if system_path else "- Design system: none.")
    ready = [d for d in designs if not d.get("error")]
    if ready:
        lines.append("- Design folders: " + "; ".join(f"`{d['label']}` ({d['name']}, {d['screens']} screens)" for d in ready[:10]))
        large = [d["label"] for d in ready[:10] if (d.get("screens") or 0) > 8]
        if large:
            lines.append("- Too many screens for one agent to read with their CSS: " + ", ".join(f"`{x}`" for x in large)
                         + ". Split work on these into items of about 8 screens each, and name the screens and classes per item.")
    else:
        lines.append(f"- Design folders: none under `{DESIGN_DIR}/`.")
    return "\n".join(lines)


async def context(orch, checkout: Path, main_path: str | None) -> tuple[str, dict[str, Any]]:
    """The Orch context for one turn, as prompt text plus a summary for the page."""
    from orchestrator.interview_workflows import examples
    system, root = await _design_system(checkout, main_path)
    system_path = (str(root / system["path"]) if system["path"] != "." else str(root)) if system else None
    designs = await asyncio.to_thread(discover_design_files, checkout)
    rated = await examples(orch)
    text = "\n\n".join(part for part in [
        GUIDE,
        BUILD_WORKFLOW,
        profiles_context(orch),
        rated,
        design_context(system_path, designs),
    ] if part)
    summary = {"workflows": [], "design_system": system_path,
               "designs": [d["label"] for d in designs if not d.get("error")]}
    return text, summary


REPLAN = """## Revising a mission
The developer is changing the plan of the mission below, which has already started. Ask what changed if it is not
clear, then return the whole revised plan as one task-plan block, not only the changes. Rules for the new plan:
- Keep the id of every step that stays. Steps are matched by id.
- A done step keeps its result and does not run again. To redo it, give it a new id.
- A failed or cancelled step restarts from your revised definition, so fix what made it fail when you know.
- A running step keeps its current task; the developer can start it over to use your new definition. It cannot be
  removed from the plan while it runs.
- Steps you leave out are dropped. Every agent step that is ready starts as soon as the developer applies the plan.
"""


async def mission_context(orch, mission_id: str, workspace_id: str) -> str:
    mission = await orch.missions.get(mission_id)
    if mission["workspace_id"] != workspace_id:
        raise ValueError("That mission belongs to another checkout")
    steps = []
    for item in mission["items"]:
        task = item.get("task") or {}
        steps.append({"id": item["item_id"], "title": item["title"], "status": item["status"],
                      "task_status": task.get("status"), "task_phase": task.get("phase"), "branch": task.get("branch"),
                      "error": item.get("error")})
    return (REPLAN + f"\nMission: {mission['title']}\n\nStep statuses:\n```json\n{json.dumps(steps, indent=1)}\n```\n\n"
            "Current plan:\n```json\n" + json.dumps(mission["plan"], indent=1) + "\n```")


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
    mission_id = body.get("mission_id")
    if mission_id is not None:
        if not isinstance(mission_id, str) or not mission_id:
            raise ValueError("mission_id must be a mission id")
        orch_context += "\n\n" + await mission_context(orch, mission_id, workspace_id)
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
        plan, problems = await validate_plan(orch, raw)
    if parse_error:
        problems.append({"path": "", "message": parse_error})
    return {"reply": visible or "Here is the plan.", "plan": plan, "problems": problems, "context": summary}
