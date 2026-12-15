"""Scripted agent backend for smoke runs and tests. Never used for user profiles.

FakeAgent answers each graph node assignment with an ``orchestrator-result``
block. It reads the node label, allowed statuses and required outputs from the
rendered assignment (``protocol.envelope.render_inbound``), so every node gets a
valid reply without a script. A script keyed by node label overrides replies in
order: a status, a raw reply text, or a turn error such as a usage limit.

When the assignment names a task checkout and the role may write, the agent
commits a small file there, the way a real implementer hands off committed work.
"""

from __future__ import annotations

import json
import re
import subprocess
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

from orchestrator.agents.base import Agent, AgentStatus, HealthStatus, ThreadInfo, TurnResult
from orchestrator.protocol.envelope import FENCE
from orchestrator.protocol.events import StreamEvent

# Matched by fallback.is_limit_error, like a real provider's limit message.
USAGE_LIMIT_ERROR = "You've hit your usage limit. Try again at 1:20 PM."

_LABEL = re.compile(r"^## Assignment \((.*)\)\s*$", re.MULTILINE)
_ALLOWED = re.compile(r"^Allowed status values: (.*)\.\s*$", re.MULTILINE)
_OUTPUTS = re.compile(r"^Required outputs keys: (.*)\.\s*$", re.MULTILINE)
_CHECKOUT = re.compile(r"The task has selected this checkout: (.+?) on branch ")
# Repair prompts repeat the schema instead of the assignment header.
_SCHEMA = re.compile(r"```" + FENCE + r"\s*\n(.*?)\n\s*```", re.DOTALL)
_FORWARD = ("approved", "done")


@dataclass
class FakeReply:
    """One scripted turn. Unset fields fall back to a valid forward reply."""
    status: str | None = None
    summary: str = ""
    outputs: dict[str, Any] = field(default_factory=dict)
    findings: list[dict[str, Any]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    error: str | None = None
    text: str | None = None
    edit: bool | None = None
    # Repository path the committed change touches, such as a UI file.
    path: str | None = None


@dataclass
class FakeTurn:
    label: str
    status: str | None
    error: str | None
    thread_id: str


def _request(message: str) -> tuple[str | None, list[str], list[str]]:
    label = _LABEL.search(message)
    allowed = _ALLOWED.search(message)
    outputs = _OUTPUTS.search(message)
    if allowed:
        statuses = [s.strip() for s in allowed.group(1).split(",") if s.strip()]
        keys = [k.strip() for k in outputs.group(1).split(",") if k.strip()] if outputs else []
        return (label.group(1) if label else None), statuses, keys
    schema = _SCHEMA.search(message)
    if schema:
        try:
            data = json.loads(schema.group(1))
            statuses = [s.strip() for s in str(data.get("status", "")).split("|") if s.strip()]
            keys = [k for k in (data.get("outputs") or {}) if not k.startswith("<")]
            return None, statuses, keys
        except (ValueError, AttributeError):
            pass
    return (label.group(1) if label else None), [], []


def _forward(allowed: list[str]) -> str:
    for status in _FORWARD:
        if status in allowed:
            return status
    return allowed[0] if allowed else "done"


class FakeAgent(Agent):
    """In-process agent whose turns are scripted. ``turns`` records every reply."""

    def __init__(self, agent_id: str, role, script: dict[str, list[FakeReply]] | None = None,
                 turns: list[FakeTurn] | None = None):
        super().__init__(agent_id, role)
        self.status = AgentStatus.RUNNING
        self.script = script if script is not None else {}
        self.turns = turns if turns is not None else []
        self._labels: dict[str, str] = {}

    async def start(self) -> None:
        self.status = AgentStatus.RUNNING

    async def stop(self) -> None:
        self.status = AgentStatus.STOPPED

    async def health_check(self) -> HealthStatus:
        return HealthStatus(healthy=self.status == AgentStatus.RUNNING)

    async def start_thread(self, cwd=None, model=None, thread_id=None) -> ThreadInfo:
        info = ThreadInfo(thread_id=thread_id or uuid.uuid4().hex, agent_id=self.agent_id, cwd=cwd, model=model)
        self._register_thread(info)
        return info

    async def resume_thread(self, thread_id: str) -> ThreadInfo:
        return self._get_thread(thread_id) or await self.start_thread(thread_id=thread_id)

    async def list_threads(self) -> list[ThreadInfo]:
        return list(self._threads.values())

    async def interrupt(self, thread_id: str) -> None:
        return None

    def reply(self, thread_id: str, message: str) -> TurnResult:
        label, allowed, keys = _request(message)
        label = label or self._labels.get(thread_id) or "unknown"
        self._labels[thread_id] = label
        queue = self.script.get(label) or []
        scripted = queue.pop(0) if queue else FakeReply()
        if scripted.error:
            self.turns.append(FakeTurn(label, None, scripted.error, thread_id))
            return TurnResult(thread_id=thread_id, full_text="", events=[], error=scripted.error)
        if scripted.text is not None:
            self.turns.append(FakeTurn(label, None, None, thread_id))
            return TurnResult(thread_id=thread_id, full_text=scripted.text, events=[])
        status = scripted.status or _forward(allowed)
        outputs = {key: f"Fake {key} from {label}." for key in keys}
        outputs.update(scripted.outputs)
        artifacts: dict[str, Any] = {}
        checkout = _CHECKOUT.search(message)
        writes = self.role.sandbox != "read-only"
        if checkout and (scripted.edit if scripted.edit is not None else writes):
            artifacts["commit"] = _commit(checkout.group(1), label, scripted.path)
        envelope = {"status": status, "summary": scripted.summary or f"{label} returned {status}.",
                    "outputs": outputs, "findings": scripted.findings, "artifacts": artifacts,
                    "questions": scripted.questions, "next": None}
        self.turns.append(FakeTurn(label, status, None, thread_id))
        text = f"Fake {label} turn.\n\n```{FENCE}\n{json.dumps(envelope)}\n```"
        return TurnResult(thread_id=thread_id, full_text=text, events=[])

    async def send_message(self, thread_id: str, message: str, model: str | None = None) -> TurnResult:
        if not self._get_thread(thread_id):
            await self.start_thread(thread_id=thread_id)
        return self.reply(thread_id, str(message))

    async def stream_message(self, thread_id: str, message: str, model: str | None = None) -> AsyncIterator[StreamEvent]:
        result = await self.send_message(thread_id, message, model)
        if result.full_text:
            yield StreamEvent("item/agentMessage/delta", {"delta": result.full_text})
        yield StreamEvent("turn/completed", {"turn": {"status": "failed" if result.error else "completed",
                                                      "error": result.error}})


def _commit(checkout: str, label: str, relative: str | None = None) -> str:
    """Commit one small file so review sees committed work, then return HEAD."""
    root = Path(checkout)
    path = root / relative if relative else root / "fake-agent" / (re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") + ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(f"{label} turn {uuid.uuid4().hex[:8]}\n")
    identity = ["-c", "user.name=Fake Agent", "-c", "user.email=fake-agent@localhost"]
    subprocess.run(["git", "add", str(path)], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", *identity, "commit", "-q", "-m", f"{label}: fake change"], cwd=root, check=True, capture_output=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True).stdout.strip()
