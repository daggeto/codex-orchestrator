"""Interviewer conversations: an open chat that keeps working when the page is closed.

There is one conversation per workspace, and one per mission for Change plan. The
messages, the proposed plan and the turn state live in the ``interviews`` table, so
any page can show them. A turn is a background task owned by the server: the page
posts a message, gets the state back at once and reads the answer later.

Each turn is one headless provider CLI run in the checkout. Claude turns resume one
CLI session per conversation, so the interviewer remembers what it read and did, the
way a terminal session does. When that session is gone, or the profile uses another
provider, the saved messages are sent instead.

The interviewer has full access: it edits files, runs commands and uses the network
as the user running Orch. Set the profile's sandbox to read-only to take that away.
While another agent works in the same checkout the turn runs with read-only tools.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import shutil
import signal
import tempfile
import uuid
from pathlib import Path
from typing import Any

from orchestrator import workspace_assistant
from orchestrator.agents.base import agent_environment
from orchestrator.builder_assistant import MAX_CHARS, MAX_MESSAGES, AssistantError, _reply_text, image_read_settings
from orchestrator.design_interview import _image_refs
from orchestrator.providers import get_provider
from orchestrator.state.models import now
from orchestrator.task_interview import (
    context_sections, interviewer_role, live_context, split_plan, standing_instructions, turn_text)
from orchestrator.tasks import Conflict
from orchestrator.workflows.task_plan import submission, validate_plan

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 3600
MAX_TRANSCRIPT = 200_000  # The prompt is a command line argument, so it has a size limit.
FULL_TOOLS = workspace_assistant.CLAUDE_TOOLS
READ_TOOLS = "Read,Grep,Glob,LS,WebFetch,WebSearch"
INTERRUPTED = ("Orch stopped before this answer was finished. Anything the interviewer had already changed is "
               "still there. Try again to continue.")
STOPPED = "You stopped this answer. Anything the interviewer had already changed is still there."


class SessionMissing(Exception):
    """The provider no longer has the CLI session this conversation used."""


def interview_id(workspace_id: str, mission_id: str | None) -> str:
    return f"mission:{mission_id}" if mission_id else f"workspace:{workspace_id}"


def command(provider: str, model: str | None, effort: str | None, system: str, prompt: str, cwd: str, out: Path,
            full: bool, session: str | None, resume: bool, images: list[str]) -> list[str]:
    """One headless turn. The user's own Claude settings and deny rules still apply."""
    if provider == "claude":
        cmd = [shutil.which("claude") or "claude", "--print", "--verbose", "--output-format", "stream-json",
               "--append-system-prompt", system, "--resume" if resume else "--session-id", session or ""]
        if full:
            cmd += ["--permission-mode", "acceptEdits", "--allowedTools", FULL_TOOLS]
        else:
            cmd += ["--tools", READ_TOOLS, "--allowedTools", READ_TOOLS]
        if images:
            cmd += ["--settings", image_read_settings(images)]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["--effort", effort]
        return cmd + ["--", prompt]
    if provider == "codex":
        cmd = [shutil.which("codex") or "codex", "exec", "--skip-git-repo-check", "--ephemeral", "-C", cwd,
               "--color", "never", "-o", str(out), "--sandbox", "workspace-write" if full else "read-only"]
        if full:
            cmd += ["-c", "sandbox_workspace_write.network_access=true"]
        if model:
            cmd += ["-m", model]
        if effort:
            cmd += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        for path in images:
            cmd += ["-i", path]
        return cmd + ["--", f"<instructions>\n{system}\n</instructions>\n\n{prompt}"]
    raise AssistantError(f"The interviewer does not support provider '{provider}' yet")


def stream_event(line: str) -> dict[str, Any]:
    """One Claude stream line as an object; {} for anything else. Key order is not fixed, so parse it."""
    try:
        event = json.loads(line)
    except ValueError:
        return {}
    return event if isinstance(event, dict) else {}


def activity_of(event: dict[str, Any]) -> str | None:
    """A short label for what a Claude stream event is doing, or None."""
    message = event.get("message")
    blocks = message.get("content") if event.get("type") == "assistant" and isinstance(message, dict) else []
    for block in reversed(blocks if isinstance(blocks, list) else []):
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        given = block.get("input") if isinstance(block.get("input"), dict) else {}
        path = given.get("file_path") or given.get("path") or given.get("notebook_path")
        name = block.get("name")
        if name == "Bash":
            detail = given.get("description") or given.get("command")
            return ("Running: " + " ".join(str(detail).split())[:120]) if detail else "Running a command"
        if name in ("Read", "LS"):
            return f"Reading {Path(str(path)).name}" if path else "Reading files"
        if name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
            return f"Editing {Path(str(path)).name}" if path else "Editing files"
        if name in ("Grep", "Glob"):
            return "Searching the code"
        if name in ("WebFetch", "WebSearch"):
            return "Looking on the web"
        return "Working"
    return None


async def _stop_process(proc) -> None:
    """Ask the CLI to stop, so it can end the commands it started, then end its process group."""
    for sign, seconds in ((signal.SIGTERM, 4), (signal.SIGKILL, 2)):
        try:
            os.killpg(proc.pid, sign)
        except (ProcessLookupError, PermissionError):
            return
        for _ in range(seconds * 10):
            if proc.returncode is not None:
                break
            await asyncio.sleep(0.1)


async def run_cli(cmd: list[str], cwd: str, on_line) -> tuple[int, str, str]:
    """Run one turn and pass each output line on. The stdout returned is the CLI's result line."""
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, start_new_session=True, env={**agent_environment(), "NO_COLOR": "1"})

    last, result, errors = "", "", b""

    async def read_output() -> None:
        # Read in chunks: one line can hold a whole image, past the stream reader's line limit.
        nonlocal last, result
        rest = b""
        while chunk := await proc.stdout.read(65536):
            *complete, rest = (rest + chunk).split(b"\n")
            for raw in complete:
                if raw.strip():
                    last = raw.decode(errors="replace")
                    if stream_event(last).get("type") == "result":
                        result = last
                    await on_line(last)

    async def read_errors() -> None:
        nonlocal errors
        while chunk := await proc.stderr.read(65536):
            errors = (errors + chunk)[-20_000:]

    reader = asyncio.gather(read_output(), read_errors())
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            # A server the interviewer left running can hold the pipes open, and proc.wait() waits
            # for those too. Watch the process itself, then give the last output a moment.
            while proc.returncode is None:
                await asyncio.sleep(0.1)
            done, _ = await asyncio.wait({reader}, timeout=3)
            if done:
                reader.result()
    finally:
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
        if proc.returncode is None:
            await _stop_process(proc)
    return proc.returncode or 0, result or last, errors.decode(errors="replace")


class InterviewService:
    def __init__(self, orch):
        self.orch = orch
        self.store = orch.store
        self._turns: dict[str, asyncio.Task] = {}
        self._activity: dict[str, str] = {}
        self._stopped: set[str] = set()
        self._lock = asyncio.Lock()

    # ── Lifecycle ───────────────────────────────────────────────────────

    async def start(self) -> None:
        """Answers that were running when the backend last stopped cannot finish; say so in the chat."""
        for row in await self.store.rows("SELECT * FROM interviews WHERE status='running'"):
            await self._finish(row["interview_id"], {"content": INTERRUPTED, "error": True})

    async def stop(self) -> None:
        turns = list(self._turns.values())
        for turn in turns:
            turn.cancel()
        await asyncio.gather(*turns, return_exceptions=True)

    async def running(self) -> list[dict[str, Any]]:
        return await self.store.rows("SELECT interview_id, workspace_id, turn_started_at FROM interviews WHERE status='running'")

    # ── Reading ─────────────────────────────────────────────────────────

    async def _row(self, workspace_id: str, mission_id: str | None) -> dict[str, Any] | None:
        return await self.store.one("SELECT * FROM interviews WHERE interview_id=?", (interview_id(workspace_id, mission_id),))

    async def get(self, workspace_id: str, mission_id: str | None = None) -> dict[str, Any]:
        await self._place(workspace_id, mission_id)
        row = await self._row(workspace_id, mission_id)
        role = self.orch.roles.get("task-interviewer")
        view = {"workspace_id": workspace_id, "mission_id": mission_id,
                "full_access": role is None or role.sandbox != "read-only"}
        if not row:
            return {**view, "status": "idle", "messages": [], "plan": None, "problems": [], "started": {},
                    "mission": None, "turn_started_at": None, "activity": None}
        running = row["status"] == "running"
        return {**view, **{key: row[key] for key in ("status", "messages", "plan", "problems", "started")},
                "mission": row["started_mission_id"], "turn_started_at": row["turn_started_at"] if running else None,
                "activity": self._activity.get(row["interview_id"]) if running else None}

    async def _place(self, workspace_id: str, mission_id: str | None) -> dict[str, Any]:
        workspace = await self.store.workspace_record(workspace_id)
        if not workspace:
            raise LookupError("Workspace not found")
        if mission_id:
            mission = await self.store.one("SELECT workspace_id FROM missions WHERE mission_id=?", (mission_id,))
            if not mission:
                raise LookupError("Mission not found")
            if mission["workspace_id"] != workspace_id:
                raise ValueError("That mission belongs to another checkout")
        return workspace

    # ── Changing ────────────────────────────────────────────────────────

    async def _ready(self, workspace_id: str, mission_id: str | None) -> dict[str, Any]:
        workspace = await self._place(workspace_id, mission_id)
        if workspace["status"] != "active" or not Path(workspace["path"]).is_dir():
            raise ValueError(f"The checkout is not available: {workspace['path']}")
        if self.orch.engine.draining:
            raise Conflict("Orch is about to restart. Send this again in a moment.")
        interviewer_role(self.orch)
        return workspace

    async def send(self, workspace_id: str, mission_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        """Save the message and start answering it. Returns at once."""
        content, message_id = body.get("content"), body.get("message_id")
        if not isinstance(content, str) or len(content) > MAX_CHARS:
            raise ValueError(f"The message must be text of at most {MAX_CHARS} characters")
        if not isinstance(message_id, str) or not 0 < len(message_id) <= 100:
            raise ValueError("message_id must be a short string")
        message: dict[str, Any] = {"id": message_id, "role": "user", "content": content.strip(), "at": now()}
        ref = _image_refs([body])[0]
        if ref:
            images = await self.orch.attachments.resolve_drafts(workspace_id, [ref])
            if not all(aid in images for aid in ref["attachment_ids"]):
                raise ValueError("An attached image expired or was removed. Attach it again.")
            message["attachments"] = ref
            message["files"] = [{"attachment_id": aid, "filename": images[aid]["filename"]} for aid in ref["attachment_ids"]]
        if not message["content"] and not ref:
            raise ValueError("Write a message first")
        workspace = await self._ready(workspace_id, mission_id)
        async with self._lock:
            row = await self._row(workspace_id, mission_id)
            # A repeated request (a lost response, a double click) must not run the message twice.
            if row and any(item.get("id") == message_id for item in row["messages"]):
                return await self.get(workspace_id, mission_id)
            await self._begin(workspace, mission_id, row, [*(row["messages"] if row else []), message])
        return await self.get(workspace_id, mission_id)

    async def retry(self, workspace_id: str, mission_id: str | None) -> dict[str, Any]:
        """Answer the last message again after an error, a stop or a restart."""
        workspace = await self._ready(workspace_id, mission_id)
        async with self._lock:
            row = await self._row(workspace_id, mission_id)
            messages = list(row["messages"]) if row else []
            while messages and messages[-1].get("error"):
                messages.pop()
            if not messages or messages[-1]["role"] != "user":
                raise ValueError("There is no unanswered message to try again")
            await self._begin(workspace, mission_id, row, messages)
        return await self.get(workspace_id, mission_id)

    async def _begin(self, workspace, mission_id, row, messages) -> None:
        if row and row["status"] == "running":
            raise Conflict("The interviewer is still answering. Wait for it or stop it first.")
        key, stamp = interview_id(workspace["workspace_id"], mission_id), now()
        await self.store.write(
            "INSERT INTO interviews (interview_id,workspace_id,mission_id,status,messages_json,turn_started_at,created_at,updated_at) "
            "VALUES (?,?,?,'running',?,?,?,?) ON CONFLICT(interview_id) DO UPDATE SET status='running', "
            "messages_json=excluded.messages_json, turn_started_at=excluded.turn_started_at, updated_at=excluded.updated_at",
            (key, workspace["workspace_id"], mission_id, json.dumps(messages), stamp, stamp, stamp))
        turn = asyncio.create_task(self._turn(key, workspace, mission_id))
        self._turns[key] = turn
        turn.add_done_callback(lambda done: self._turns.pop(key, None) if self._turns.get(key) is done else None)

    async def stop_turn(self, workspace_id: str, mission_id: str | None) -> dict[str, Any]:
        await self._place(workspace_id, mission_id)
        key = interview_id(workspace_id, mission_id)
        turn = self._turns.get(key)
        if turn and not turn.done():
            self._stopped.add(key)
            turn.cancel()
            await asyncio.gather(turn, return_exceptions=True)
            self._stopped.discard(key)
            # Cancelled before its first step, the turn never got to close the conversation.
            row = await self._row(workspace_id, mission_id)
            if row and row["status"] == "running":
                await self._finish(key, {"content": STOPPED, "error": True})
        return await self.get(workspace_id, mission_id)

    async def reset(self, workspace_id: str, mission_id: str | None) -> dict[str, Any]:
        """Start over with an empty conversation."""
        await self._place(workspace_id, mission_id)
        async with self._lock:
            row = await self._row(workspace_id, mission_id)
            if row and row["status"] == "running":
                raise Conflict("The interviewer is still answering. Stop it first.")
            await self.store.write("DELETE FROM interviews WHERE interview_id=?", (interview_id(workspace_id, mission_id),))
        return await self.get(workspace_id, mission_id)

    async def adopt(self, workspace_id: str, mission_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        """Take over a chat an older page kept in the browser. Never replaces a saved conversation."""
        await self._place(workspace_id, mission_id)
        raw = body.get("messages")
        if not isinstance(raw, list):
            raise ValueError("messages must be a list")
        messages = [{"id": uuid.uuid4().hex, "role": item["role"], "content": item["content"][:MAX_CHARS]}
                    for item in raw if isinstance(item, dict) and item.get("role") in ("user", "assistant")
                    and isinstance(item.get("content"), str) and not item.get("error")]
        if messages and messages[-1]["role"] == "user":
            messages.append({"id": uuid.uuid4().hex, "role": "assistant", "content": INTERRUPTED, "error": True})
        plan, problems = (None, [])
        if body.get("plan") is not None:
            plan, problems = await validate_plan(self.orch, body["plan"])
        started = body.get("started") if isinstance(body.get("started"), dict) else {}
        mission = body.get("mission") if isinstance(body.get("mission"), str) else None
        if messages:
            stamp = now()
            await self.store.write(
                "INSERT OR IGNORE INTO interviews (interview_id,workspace_id,mission_id,status,messages_json,plan_json,problems_json,"
                "started_json,started_mission_id,created_at,updated_at) VALUES (?,?,?,'idle',?,?,?,?,?,?,?)",
                (interview_id(workspace_id, mission_id), workspace_id, mission_id, json.dumps(messages),
                 json.dumps(plan) if plan else None, json.dumps(problems), json.dumps(started), mission, stamp, stamp))
        return await self.get(workspace_id, mission_id)

    async def mark_started(self, workspace_id: str, plan: Any, item_id: str | None = None, task_id: str | None = None,
                           mission_id: str | None = None) -> None:
        """Remember what the conversation's plan started, so every page links to it."""
        row = await self._row(workspace_id, None)
        if not row or row["plan"] is None or row["plan"] != plan:
            return
        started = {**row["started"], **({item_id: task_id} if item_id and task_id else {})}
        await self.store.write("UPDATE interviews SET started_json=?, started_mission_id=COALESCE(?,started_mission_id), updated_at=? "
                               "WHERE interview_id=?", (json.dumps(started), mission_id, now(), row["interview_id"]))

    async def _finish(self, key: str, message: dict[str, Any], plan: dict[str, Any] | None = None,
                      problems: list[dict[str, str]] | None = None) -> None:
        """Add the answer and end the turn. The conversation may have grown nowhere else while it ran."""
        row = await self.store.one("SELECT messages_json FROM interviews WHERE interview_id=?", (key,))
        if not row:
            return
        messages = [*row["messages"], {"id": uuid.uuid4().hex, "role": "assistant", "at": now(), **message}]
        fields, values = ["status='idle'", "messages_json=?", "updated_at=?"], [json.dumps(messages), now()]
        if plan is not None:
            fields += ["plan_json=?", "problems_json=?", "started_json='{}'", "started_mission_id=NULL"]
            values += [json.dumps(plan), json.dumps(problems or [])]
        elif problems:
            fields.append("problems_json=?")
            values.append(json.dumps(problems))
        await self.store.write(f"UPDATE interviews SET {', '.join(fields)} WHERE interview_id=?", (*values, key))

    # ── One turn ────────────────────────────────────────────────────────

    async def _turn(self, key: str, workspace: dict[str, Any], mission_id: str | None) -> None:
        self._activity[key] = ""
        try:
            await self._answer(key, workspace, mission_id)
        except asyncio.CancelledError:
            await self._finish(key, {"content": STOPPED if key in self._stopped else INTERRUPTED, "error": True})
        except (AssistantError, ValueError, LookupError, Conflict) as exc:
            await self._finish(key, {"content": str(exc), "error": True})
        except Exception as exc:  # noqa: BLE001 - the chat must never stay "thinking" after a failure
            logger.exception("Interviewer turn failed (%s)", key)
            await self._finish(key, {"content": f"The interviewer failed: {exc}", "error": True})
        finally:
            self._activity.pop(key, None)

    async def _answer(self, key: str, workspace: dict[str, Any], mission_id: str | None) -> None:
        path = workspace["path"]
        role = interviewer_role(self.orch)
        get_provider(role.backend)
        full, busy = role.sandbox != "read-only", []
        lock = workspace_assistant._locks.setdefault(os.path.realpath(path), asyncio.Lock())
        if full:
            busy = await workspace_assistant.busy_agents(self.orch, path)
            if lock.locked():
                busy.append("another chat")
            full = not busy
        if full:
            await lock.acquire()
        try:
            before = await workspace_assistant.snapshot(path) if full else {}
            text = await self._reply(key, workspace, mission_id, role, full, busy)
            files = workspace_assistant.changed(before, await workspace_assistant.snapshot(path)) if full else []
        finally:
            if full:
                lock.release()
        await self._save_reply(key, workspace["workspace_id"], mission_id, text, files)

    async def _reply(self, key, workspace, mission_id, role, full, busy) -> str:
        row = await self.store.one("SELECT * FROM interviews WHERE interview_id=?", (key,))
        repository = await self.store.one("SELECT name, main_path FROM repositories WHERE repository_id=?", (workspace["repository_id"],))
        sections = await context_sections(self.orch, Path(workspace["path"]), repository["main_path"] if repository else None)
        live = await live_context(self.orch, workspace, repository, mission_id, full, busy)
        hashes = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in sections.items()}
        session = row["session"] or {}
        resume = role.backend == "claude" and session.get("provider") == "claude" and bool(session.get("id"))
        try:
            return await self._run_turn(key, workspace, role, full, row["messages"], sections, hashes, live, session if resume else None)
        except SessionMissing:
            logger.info("Interviewer session is gone; continuing %s from the saved messages", key)
            return await self._run_turn(key, workspace, role, full, row["messages"], sections, hashes, live, None)

    async def _run_turn(self, key, workspace, role, full, messages, sections, hashes, live, session) -> str:
        if session:
            # The CLI session holds the earlier messages. Send what came after its last answer, plus facts that changed.
            answered = max((i for i, item in enumerate(messages) if item["role"] == "assistant" and not item.get("error")), default=-1)
            history = [item for item in messages[answered + 1:] if not item.get("error")][-MAX_MESSAGES:]
            sent = session.get("sections") or {}
            changed = [text for name, text in sections.items() if sent.get(name) != hashes[name]]
            facts = "\n\n".join(["# Updated since your earlier turns", *changed]) if changed else ""
        else:
            history = [item for item in messages if not item.get("error")][-MAX_MESSAGES:]
            facts = ""
        refs = _image_refs(history)
        images = await self.orch.attachments.resolve_drafts(workspace["workspace_id"], [ref for ref in refs if ref])
        chat = (history[0]["content"] if len(history) == 1 and not refs[0]
                else "\n\n".join(turn_text(item, ref, images) for item, ref in zip(history, refs)))
        if len(chat) > MAX_TRANSCRIPT:
            chat = "(The start of this conversation was left out.)\n\n" + chat[-MAX_TRANSCRIPT:]
        prompt = "\n\n".join(part for part in (facts, live, "# Conversation\n\n" + chat) if part)
        system = "\n\n".join([role.system_prompt, standing_instructions(), *sections.values()])
        session_id = session["id"] if session else str(uuid.uuid4())
        saved = False

        async def on_line(line: str) -> None:
            nonlocal saved
            if role.backend != "claude":
                return
            event = stream_event(line)
            label = activity_of(event)
            if label:
                self._activity[key] = label
            # Once the model has answered anything, the session exists and can be resumed, even after a stop.
            if not saved and event.get("type") == "assistant":
                saved = True
                await self.store.write("UPDATE interviews SET session_json=? WHERE interview_id=?", (
                    json.dumps({"provider": "claude", "id": session_id, "sections": hashes}), key))

        with tempfile.TemporaryDirectory(prefix="orch-interview-") as scratch:
            out = Path(scratch) / "reply.md"
            cmd = command(role.backend, role.model, role.effort, system, prompt, workspace["path"], out, full,
                          session_id, bool(session), [row["path"] for row in images.values()])
            try:
                code, stdout, stderr = await run_cli(cmd, workspace["path"], on_line)
            except FileNotFoundError:
                raise AssistantError(f"The {role.backend} CLI is not installed or not on PATH") from None
            except TimeoutError:
                raise AssistantError(f"The interviewer did not finish within {TIMEOUT_SECONDS // 60} minutes") from None
            if session and code and "No conversation found" in stderr + stdout:
                raise SessionMissing
            reply = _reply_text(role.backend, code, stdout, stderr, out)
            if not reply:
                raise AssistantError("The interviewer finished without an answer. Anything it changed is still there.")
            return reply

    async def _save_reply(self, key, workspace_id, mission_id, text, files) -> None:
        visible, raw, parse_error = split_plan(text)
        start = isinstance(raw, dict) and raw.pop("start", None) is True
        plan, problems = await validate_plan(self.orch, raw) if raw is not None else (None, [])
        if parse_error:
            problems.append({"path": "", "message": parse_error})
        message: dict[str, Any] = {"content": visible or "Here is the plan."}
        if files:
            message["changed_files"] = files[:200]
        started: dict[str, str] = {}
        mission = None
        # Change plan is applied on the page, because it can stop or restart steps that already ran.
        if start and plan and not problems and not mission_id:
            try:
                started, mission = await self._start_plan(key, workspace_id, plan)
            except (Conflict, ValueError, LookupError, RuntimeError) as exc:
                message["content"] += f"\n\nThe plan could not be started: {exc}"
        await self._finish(key, message, plan, problems)
        if started or mission:
            for item_id, task_id in (started or {None: None}).items():
                await self.mark_started(workspace_id, plan, item_id, task_id, mission)

    async def _start_plan(self, key, workspace_id, plan) -> tuple[dict[str, str], str | None]:
        """Start a plan the developer asked for in the chat, the same way the page's button does."""
        items = plan["items"]
        attempt = uuid.uuid4().hex
        if len(items) == 1 and items[0]["kind"] != "human":
            from orchestrator import interview_workflows
            prompt, kind, settings = submission(plan, items[0])
            task = await self.orch.tasks.submit(workspace_id, prompt, kind, settings, idempotency_key=attempt)
            await interview_workflows.record(self.orch, plan, items[0], task)
            return {items[0]["id"]: task["task_id"]}, None
        row = await self.store.one("SELECT messages_json FROM interviews WHERE interview_id=?", (key,))
        chat = [{"role": m["role"], "content": m["content"]} for m in row["messages"] if not m.get("error")]
        mission = await self.orch.missions.create(workspace_id, plan, attempt, chat)
        return {}, mission["mission_id"]
