"""Design brief interview: a chat that ends in a brief for Claude Desktop.

The web page sends the whole conversation each turn, so the interview is
stateless, like the builder assistant. Each turn runs the ``design-interviewer``
profile's CLI once in the workspace checkout with read-only file tools, so it can
answer from the code instead of asking.

When the agent has enough, it appends a fenced ``design-brief`` block. The server
wraps that block in a deterministic frame: metadata, the absolute target folder,
instructions for Claude Desktop and the design folder contract the task composer
discovers (see ``design_files.py``). Paths and structure therefore never depend
on the model.
"""
from __future__ import annotations

import asyncio
import json
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from orchestrator.builder_assistant import AssistantError, MAX_MESSAGES, TIMEOUT_SECONDS, _clean_messages, _command, _reply_text, _run
from orchestrator.design_files import DESIGN_DIR, MANIFEST, MANIFEST_VERSION
from orchestrator.design_system import interviewer_context, load_design_system
from orchestrator.providers import get_provider

ROLE = "design-interviewer"
FENCE = "design-brief"
# The brief holds its own fenced blocks (wireframes, JSON), so the opening fence
# is found first and the block runs to the LAST matching closing fence.
_OPEN = re.compile(r"^(`{3,}|~{3,})[ \t]*" + FENCE + r"[ \t]*$", re.MULTILINE)
CLAUDE_TOOLS = "Read,Grep,Glob"
_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(value: str) -> str:
    slug = _SLUG.sub("-", (value or "").lower()).strip("-")[:64].strip("-")
    return slug or "design"


def split_brief(text: str) -> tuple[str, dict[str, str] | None]:
    """Return (visible reply, {slug, name, body} or None) from the agent's reply."""
    opening = _OPEN.search(text)
    if not opening:
        return text.strip(), None
    fence = opening.group(1)
    rest = text[opening.end():]
    closes = list(re.finditer(r"^" + re.escape(fence) + r"[ \t]*$", rest, re.MULTILINE))
    if not closes:
        return text.strip(), None
    close = closes[-1]
    inner = rest[:close.start()]
    visible = (text[:opening.start()] + rest[close.end():]).strip()
    meta, body_lines, header = {}, [], True
    for line in inner.strip("\n").splitlines():
        key, sep, value = line.partition(":")
        if header and sep and key.strip().lower() in {"slug", "name"}:
            meta[key.strip().lower()] = value.strip()
            continue
        if header and not line.strip():
            continue
        header = False
        body_lines.append(line)
    body = "\n".join(body_lines).strip()
    if not body:
        return visible, None
    name = meta.get("name") or "Untitled design"
    return visible, {"slug": slugify(meta.get("slug") or name), "name": name, "body": body}


def _manifest_example(name: str, slug: str) -> str:
    return json.dumps({
        "version": MANIFEST_VERSION, "name": name, "slug": slug, "created": "<ISO 8601 timestamp>",
        "brief": "BRIEF.md", "tokens": "tokens.json",
        "screens": [{"id": "<screen-id>-<state>", "title": "<Screen>, <state>",
                     "file": "screens/<screen-id>-<state>.html", "route": "<app route or null>",
                     "state": "default | empty | loading | sparse | dense | error | success | permission",
                     "viewport": 1440}],
    }, indent=2)


def wrap_brief(brief: dict[str, str], *, repository: str, checkout: str, branch: str | None, today: str | None = None,
               design_system: str | None = None) -> str:
    """The final brief: deterministic frame around the agent's body."""
    name, slug = brief["name"], brief["slug"]
    folder = str(Path(checkout) / DESIGN_DIR / slug)
    system_row = f"`{design_system}/`" if design_system else "none"
    system_step = (f"Read and follow the project's design system in `{design_system}/` (its README, tokens.json and "
                   "component guidelines) before you design. Where this brief and the design system disagree, ask me."
                   if design_system else "The project has no design system yet; follow the visual direction in this brief.")
    return f"""# Design brief: {name}

| | |
|---|---|
| Project | {repository} |
| Checkout | `{checkout}` |
| Branch | {branch or "unknown"} |
| Design | {name} (`{slug}`) |
| Design system | {system_row} |
| Date | {today or date.today().isoformat()} |
| Save to | `{folder}/` |

## How to work

1. Read the whole brief. Ask me about anything that blocks a good design before you start.
2. {system_step}
3. Design every screen and state listed below on a Design canvas. Follow the visual direction and the existing design system named in the brief, and avoid everything in the Avoid section.
4. When I approve the canvas, export it to the folder above exactly as described in "Deliverable". Coding agents read that folder as direction and rebuild it with the project's own components, so clarity of hierarchy, content, copy and states matters more than pixel polish.

## Deliverable

Write this folder structure:

```text
{folder}/
  {MANIFEST}       manifest (required)
  BRIEF.md          this brief, verbatim
  tokens.json       design intent: color, type, spacing and radius roles with values
  screens/          one .html file per screen and state
  assets/           images and icons the screens use (optional)
```

Rules:
- One self-contained static HTML file per screen and state, named `<screen-id>-<state>.html` (for example `{slug}-empty.html`). Inline the CSS. No JavaScript frameworks, no CDN links, no remote fonts or images: put any asset in `assets/` and link it relatively.
- Use real content and copy from the brief, never lorem ipsum. Use semantic HTML: real buttons, links, labels and headings.
- Each screen file shows exactly one state at its intended viewport width.
- `tokens.json` names roles, not just values, for example `{{"color": {{"surface": "#…", "text": "#…", "accent": "#…"}}, "type": {{"body": "…", "heading": "…"}}, "space": [4, 8, 12, 16, 24, 32], "radius": {{"control": 6}}}}`. Reuse the project's existing token names where the brief names them.
- `{MANIFEST}` lists every screen file:

```json
{_manifest_example(name, slug)}
```

{brief["body"]}

## Before you export

- [ ] Every screen and state in the States table has a file and a manifest entry.
- [ ] Copy is final and real; errors say what happened and how to recover.
- [ ] Contrast is at least 4.5:1, focus is visible, targets are at least 24px (44px on touch).
- [ ] Nothing from the Avoid list slipped in.
- [ ] `{MANIFEST}` is valid JSON and every `file` path exists.
"""


NO_DESIGN_SYSTEM = ("No design system found in this repository. Ground the design in the code you read and "
                    "established practice, and propose token roles in Visual direction.")


async def _design_system(checkout: Path, main_path: str | None) -> tuple[dict[str, Any] | None, Path | None]:
    """The design system in the checkout, or in the main checkout when a worktree has none."""
    for root in dict.fromkeys(p for p in (checkout, Path(main_path) if main_path else None) if p):
        system = await asyncio.to_thread(load_design_system, root)
        if system and not system.get("error"):
            return system, root
    return None, None


def _system_info(system, root) -> tuple[str | None, dict[str, str] | None]:
    if not system:
        return None, None
    path = str(root / system["path"]) if system["path"] != "." else str(root)
    return path, {"title": system["title"], "path": path}


def _image_refs(raw: Any) -> list[dict[str, Any] | None]:
    """Per-message attachment refs, aligned with ``_clean_messages`` output."""
    refs: list[dict[str, Any] | None] = []
    for item in raw[-MAX_MESSAGES:]:
        ref = item.get("attachments") if isinstance(item, dict) else None
        if ref is None or (isinstance(ref, dict) and not ref.get("attachment_ids")):
            refs.append(None)
        elif isinstance(ref, dict) and isinstance(ref.get("draft_id"), str) and isinstance(ref.get("attachment_ids"), list):
            refs.append({"draft_id": ref["draft_id"], "attachment_ids": ref["attachment_ids"]})
        else:
            raise ValueError("attachments must name a draft_id and a list of attachment_ids")
    return refs


def _turn(message: dict[str, str], ref: dict[str, Any] | None, images: dict[str, dict[str, Any]]) -> str:
    text = f"{'Developer' if message['role'] == 'user' else 'Designer'}:\n{message['content']}"
    if not ref:
        return text
    lines = [f"- {images[aid]['filename']}: {images[aid]['path']}" if aid in images
             else "- (an image that is no longer available)" for aid in ref["attachment_ids"]]
    return text + "\n\nAttached reference images (open each one before answering):\n" + "\n".join(lines)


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
    provider = body.get("provider") or role.backend
    if not isinstance(provider, str):
        raise ValueError("provider must be a string")
    get_provider(provider)
    model = body.get("model") or (role.model if provider == role.backend else None)
    effort = body.get("effort") or (role.effort if provider == role.backend else None)
    for key, value in (("model", model), ("effort", effort)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
    transcript = "\n\n".join(_turn(m, ref, images) for m, ref in zip(messages, refs)) + "\n\nDesigner:"
    system, system_root = await _design_system(checkout, repository["main_path"] if repository else None)
    system_path, system_info = _system_info(system, system_root)
    context = (f"## Project design system ({system_path})\n{interviewer_context(system)}" if system else NO_DESIGN_SYSTEM)
    prompt = (f"Working directory: {checkout}\nRepository: {repository['name'] if repository else checkout.name}\n\n"
              + context + "\n\n## Conversation\n\n" + transcript)
    with tempfile.TemporaryDirectory(prefix="orch-design-") as scratch:
        out = Path(scratch) / "reply.md"
        cmd = _command(provider, model, effort, role.system_prompt, prompt, out,
                       tools=CLAUDE_TOOLS if provider == "claude" else "", images=[row["path"] for row in images.values()])
        try:
            code, stdout, stderr = await _run(cmd, str(checkout))
        except FileNotFoundError:
            raise AssistantError(f"The {provider} CLI is not installed or not on PATH") from None
        except asyncio.TimeoutError:
            raise AssistantError(f"The interviewer did not answer within {TIMEOUT_SECONDS} seconds") from None
        text = _reply_text(provider, code, stdout, stderr, out)
    visible, brief = split_brief(text)
    result: dict[str, Any] = {"reply": visible or "Here is the brief.", "brief": None, "design_system": system_info}
    if brief:
        override = body.get("slug")
        if isinstance(override, str) and override.strip():
            brief["slug"] = slugify(override)
        folder = checkout / DESIGN_DIR / brief["slug"]
        result["brief"] = {
            "name": brief["name"], "slug": brief["slug"], "folder": str(folder), "exists": folder.exists(),
            "markdown": wrap_brief(brief, repository=repository["name"] if repository else checkout.name,
                                   checkout=str(checkout), branch=workspace.get("branch"), design_system=system_path),
            "body": brief["body"],
        }
    return result


async def rewrap(orch, workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Rebuild the brief frame for an edited slug without another model turn."""
    workspace = await orch.store.workspace_record(workspace_id)
    if not workspace:
        raise LookupError("Workspace not found")
    name, text = body.get("name"), body.get("body")
    if not isinstance(name, str) or not isinstance(text, str) or not text.strip():
        raise ValueError("name and body are required")
    slug = slugify(body.get("slug") if isinstance(body.get("slug"), str) else name)
    checkout = Path(workspace["path"])
    repository = await orch.store.one("SELECT name, main_path FROM repositories WHERE repository_id=?", (workspace["repository_id"],))
    system_path, _ = _system_info(*await _design_system(checkout, repository["main_path"] if repository else None))
    folder = checkout / DESIGN_DIR / slug
    return {"name": name, "slug": slug, "folder": str(folder), "exists": folder.exists(), "body": text,
            "markdown": wrap_brief({"name": name, "slug": slug, "body": text},
                                   repository=repository["name"] if repository else checkout.name,
                                   checkout=str(checkout), branch=workspace.get("branch"), design_system=system_path)}


async def prepare(orch, workspace_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Write the brief into ``design/<slug>/`` with the files Claude Design reads.

    The ``feature-designed`` workflow starts from this folder: BRIEF.md, CONTRACT.md
    and INSTRUCTIONS.md (see ``claude_design.py``)."""
    from orchestrator.claude_design import prepare_folder
    framed = await rewrap(orch, workspace_id, body)
    workspace = await orch.store.workspace_record(workspace_id)
    checkout = Path(workspace["path"])
    repository = await orch.store.one("SELECT main_path FROM repositories WHERE repository_id=?", (workspace["repository_id"],))
    system, _ = await _design_system(checkout, repository["main_path"] if repository else None)
    written = await asyncio.to_thread(prepare_folder, checkout, framed["slug"], framed["name"], framed["markdown"],
                                      system["title"] if system else None)
    return {**framed, **written, "exists": True}
