"""Interviewer conversations: turns that outlive the page. The provider CLI is a small script."""
import asyncio
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
from aiohttp import web

from orchestrator import interviews, workspace_assistant
from orchestrator.api import interview as api
from orchestrator.interviews import INTERRUPTED, STOPPED, InterviewService, activity_of, command, run_cli, stream_event
from orchestrator.roles.loader import RoleConfig
from orchestrator.state.store import StateStore

PLAN = {"brief": {"title": "Work"}, "items": [{"id": "one", "title": "One", "kind": "chat", "prompt": "Do it"}]}


def events(text, tool=None):
    lines = [{"type": "system", "subtype": "init"}]
    if tool:
        lines.append({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": tool}]}})
    lines += [{"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}},
              {"usage": {"padding": "x" * 1000}, "is_error": False, "result": text, "type": "result"}]
    return [json.dumps(line, separators=(",", ":")) for line in lines]


class InterviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = str(Path(temp.name).resolve())
        self.store = StateStore(Path(self.root) / "state.db")
        await self.store.init()
        self.addAsyncCleanup(self.store.close)
        await self.store.write("INSERT INTO repositories VALUES ('repo','Repo',?,'git',1,'now','now')", (self.root,))
        await self.store.write("INSERT INTO workspaces VALUES ('w','repo','main',?,'main','sha','active','now','now')", (self.root,))
        self.role = RoleConfig(name="task-interviewer", backend="claude", sandbox="workspace-write")
        self.orch = SimpleNamespace(
            store=self.store, roles={"task-interviewer": self.role}, registry=SimpleNamespace(agents={}),
            engine=SimpleNamespace(draining=False), attachments=SimpleNamespace(resolve_drafts=AsyncMock(return_value={})),
            tasks=SimpleNamespace(submit=AsyncMock(return_value={"task_id": "t1"})), missions=SimpleNamespace())
        self.chat = self.orch.interviews = InterviewService(self.orch)
        self.commands, self.release = [], asyncio.Event()
        self.release.set()
        self.reply = "Hello"
        for target, value in (("run_cli", self.run_cli), ("context_sections", AsyncMock(return_value={"design": "No design"}))):
            patcher = patch.object(interviews, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addAsyncCleanup(self.chat.stop)

    async def run_cli(self, cmd, cwd, on_line):
        self.commands.append(cmd)
        lines = events(self.reply, {"description": "Run the tests"})
        for line in lines[:2]:
            await on_line(line)
        await self.release.wait()
        return 0, lines[-1], ""

    async def say(self, text, message_id=None):
        return await self.chat.send("w", None, {"content": text, "message_id": message_id or text})

    async def answered(self):
        await asyncio.gather(*self.chat._turns.values())
        return await self.chat.get("w")

    async def test_answer_arrives_without_anyone_waiting(self):
        self.release.clear()
        state = await self.say("Hi")
        self.assertEqual("running", state["status"])
        while not (state := await self.chat.get("w"))["activity"]:
            await asyncio.sleep(0)
        self.assertEqual("Running: Run the tests", state["activity"])
        self.assertEqual(["Hi"], [m["content"] for m in state["messages"]])
        with self.assertRaisesRegex(RuntimeError, "still answering"):
            await self.say("Second")
        self.release.set()
        state = await self.answered()
        self.assertEqual(("idle", ["Hi", "Hello"]), (state["status"], [m["content"] for m in state["messages"]]))

    async def test_later_messages_resume_the_same_session(self):
        await self.say("Hi")
        await self.answered()
        await self.say("And now?")
        await self.answered()
        first, second = self.commands
        self.assertEqual(first[first.index("--session-id") + 1], second[second.index("--resume") + 1])
        self.assertIn("And now?", second[-1])
        self.assertNotIn("Hello", second[-1])
        self.assertNotIn("No design", second[-1])

    async def test_missing_session_falls_back_to_the_saved_messages(self):
        await self.say("Hi")
        await self.answered()
        working = self.run_cli

        async def gone(cmd, cwd, on_line):
            if "--resume" in cmd:
                return 1, "", "No conversation found with session ID: x"
            return await working(cmd, cwd, on_line)
        with patch.object(interviews, "run_cli", gone):
            await self.say("Next")
            state = await self.answered()
        self.assertEqual("Hello", state["messages"][-1]["content"])
        self.assertIn("Interviewer:\nHello", self.commands[-1][-1])

    async def test_same_message_runs_once(self):
        await self.say("Hi", "m1")
        await self.answered()
        await self.say("Hi", "m1")
        self.assertEqual(1, len(self.commands))

    async def test_stop_then_retry(self):
        self.release.clear()
        await self.say("Hi")
        while not self.commands:
            await asyncio.sleep(0)
        state = await self.chat.stop_turn("w", None)
        self.assertEqual(("idle", STOPPED, True), (state["status"], state["messages"][-1]["content"], state["messages"][-1]["error"]))
        self.assertFalse(workspace_assistant._locks[os.path.realpath(self.root)].locked())
        self.release.set()
        await self.chat.retry("w", None)
        state = await self.answered()
        self.assertEqual(["Hi", "Hello"], [m["content"] for m in state["messages"]])

    async def test_stopping_at_once_still_ends_the_turn(self):
        await self.say("Hi")
        state = await self.chat.stop_turn("w", None)
        self.assertEqual("idle", state["status"])

    async def test_backend_restart_is_reported(self):
        self.release.clear()
        await self.say("Hi")
        await self.store.write("UPDATE interviews SET status='running'")
        fresh = InterviewService(self.orch)
        await fresh.start()
        state = await fresh.get("w")
        self.assertEqual(("idle", INTERRUPTED), (state["status"], state["messages"][-1]["content"]))

    async def test_failure_never_leaves_the_chat_thinking(self):
        with patch.object(interviews, "run_cli", AsyncMock(side_effect=OSError("disk"))):
            await self.say("Hi")
            state = await self.answered()
        self.assertEqual("idle", state["status"])
        self.assertTrue(state["messages"][-1]["error"])

    async def test_an_empty_answer_is_an_error(self):
        self.reply = ""
        await self.say("Hi")
        state = await self.answered()
        self.assertIn("without an answer", state["messages"][-1]["content"])
        self.assertTrue(state["messages"][-1]["error"])

    async def test_busy_checkout_gets_a_read_only_turn(self):
        self.orch.registry.agents = {"a": SimpleNamespace(name="implementer", activity={"threads": [{"workspace": self.root}]})}
        await self.say("Hi")
        await self.answered()
        self.assertNotIn("Bash", " ".join(self.commands[0][:-1]).split("--tools", 1)[1])
        self.assertIn("implementer is working in this checkout", self.commands[0][-1])

    async def test_plan_is_kept_and_started_only_on_request(self):
        for start in (False, True):
            self.reply = "Plan\n```task-plan\n" + json.dumps({**PLAN, **({"start": True} if start else {})}) + "\n```"
            with patch.object(interviews, "validate_plan", AsyncMock(return_value=(PLAN, []))), \
                    patch.object(interviews, "submission", return_value=("Do it", "agent", {})):
                await self.say(f"Go {start}")
                state = await self.answered()
            self.assertEqual("Work", state["plan"]["brief"]["title"])
            self.assertEqual({"one": "t1"} if start else {}, state["started"])
            self.assertEqual(int(start), self.orch.tasks.submit.await_count)

    async def test_old_browser_chat_is_imported_once(self):
        old = {"messages": [{"role": "user", "content": "A"}, {"role": "assistant", "content": "B"}]}
        await self.chat.adopt("w", None, old)
        state = await self.chat.adopt("w", None, {"messages": [{"role": "user", "content": "Other"}]})
        self.assertEqual(["A", "B"], [m["content"] for m in state["messages"]])
        await self.say("C")
        await self.answered()
        self.assertIn("Interviewer:\nB", self.commands[0][-1])

    async def test_draining_backend_refuses_new_messages(self):
        self.orch.engine.draining = True
        with self.assertRaisesRegex(RuntimeError, "restart"):
            await self.say("Hi")

    async def test_routes(self):
        app = web.Application()
        app["orch"] = self.orch
        api.register(app)
        async with TestClient(TestServer(app)) as client:
            url = "/api/workspaces/w/interview"
            sent = await client.post(url + "/messages", json={"content": "Hi", "message_id": "m"})
            self.assertEqual((202, "running"), (sent.status, (await sent.json())["status"]))
            await self.answered()
            self.assertEqual(2, len((await (await client.get(url)).json())["messages"]))
            self.assertEqual([], (await (await client.delete(url)).json())["messages"])
            self.assertEqual(404, (await client.get("/api/workspaces/none/interview")).status)
            self.assertEqual(400, (await client.post(url + "/messages", json={"content": "", "message_id": "x"})).status)


class CliTests(unittest.IsolatedAsyncioTestCase):
    def test_full_access_and_read_only_commands(self):
        full = command("claude", None, None, "s", "p", "/r", Path("/o"), True, "id", False, [])
        self.assertIn("Bash", full[full.index("--allowedTools") + 1])
        read = command("claude", None, None, "s", "p", "/r", Path("/o"), False, "id", True, [])
        self.assertNotIn("Bash", read[read.index("--tools") + 1])
        self.assertIn("sandbox_workspace_write.network_access=true",
                      command("codex", None, None, "s", "p", "/r", Path("/o"), True, None, False, []))

    def test_activity_labels(self):
        self.assertEqual("Running: Run the tests", activity_of(stream_event(events("x", {"description": "Run the tests"})[1])))
        self.assertIsNone(activity_of(stream_event("not json")))

    async def test_long_lines_and_a_left_over_server(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "cli"
            script.write_text("#!/bin/sh\nhead -c 300000 /dev/zero | tr '\\0' x; echo\n"
                              "echo '{\"usage\":\"'$(printf %0500d 0)'\",\"result\":\"ok\",\"type\":\"result\"}'\n"
                              "echo '{\"type\":\"system\"}'\nsleep 12 &\n")
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
            seen, began = [], time.monotonic()

            async def on_line(line):
                seen.append(len(line))
            code, out, _ = await run_cli([str(script)], folder, on_line)
        self.assertEqual((0, "ok", 300000), (code, json.loads(out)["result"], seen[0]))
        self.assertLess(time.monotonic() - began, 10)


if __name__ == "__main__":
    unittest.main()
