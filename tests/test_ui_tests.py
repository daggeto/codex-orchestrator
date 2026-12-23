"""Playwright runs between implementation and review, with the browser and the agent faked."""
from __future__ import annotations

import io
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image

from orchestrator.workflows import ui_tests

PASSED = {"passed": 2, "failed": 0, "failures": [], "images": [], "errors": []}
FAILED = {**PASSED, "failed": 1, "failures": [{"test": "list > opens", "file": "a.spec.ts:3", "error": "not visible"}]}


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@localhost", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def png() -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (4, 4)).save(data, "PNG")
    return data.getvalue()


class UiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "repo"
        self.data = Path(folder.name).resolve() / "data"
        self.root.mkdir()
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "T")
        git(self.root, "config", "user.email", "t@localhost")
        self.write("web/playwright.config.ts", "import { defineConfig } from '@playwright/test';\n")
        self.write("web/node_modules/@playwright/test/package.json", '{"version": "1.66.1"}')
        self.write(".gitignore", "node_modules/\n")
        self.commit()
        orch = SimpleNamespace(config=SimpleNamespace(data_dir=self.data, api_port=8420), skills=None)
        self.ctx = SimpleNamespace(run_id="run-1", registry=SimpleNamespace(task_service=SimpleNamespace(orch=orch)),
                                   variables={"task_worktree": str(self.root), "task_baseline": git(self.root, "rev-parse", "HEAD")})
        browser = patch.object(ui_tests, "_browser", AsyncMock())
        browser.start()
        self.addCleanup(browser.stop)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())

    def commit(self):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "change")

    def change_ui(self, *, test=True):
        self.write("web/src/List.tsx", "export const List = 1;\n")
        if test:
            self.write("web/e2e/list.spec.ts", "import { test } from '@playwright/test';\n")
        self.commit()

    async def check(self, *results):
        send = AsyncMock(return_value="Fixed it.")
        with patch.object(ui_tests, "_playwright", AsyncMock(side_effect=list(results))) as runs:
            record = await ui_tests.check(self.ctx, send)
        return record, send, runs

    async def test_backend_changes_run_nothing(self):
        self.write("src/app.py", "x = 1\n")
        self.write("docs/page.html", "<p>\n")
        self.commit()
        record, send, runs = await self.check()
        self.assertIsNone(record)
        self.assertEqual("", ui_tests.review_note(self.ctx.variables))
        runs.assert_not_awaited()
        send.assert_not_awaited()

    async def test_passing_tests_go_straight_to_review(self):
        self.change_ui()
        record, send, _ = await self.check(PASSED)
        self.assertEqual("passed", record["status"])
        send.assert_not_awaited()
        self.assertIn("2 passed, 0 failed", ui_tests.review_note(self.ctx.variables))

    async def test_a_failure_returns_to_the_implementer(self):
        self.change_ui()
        record, send, _ = await self.check(FAILED, PASSED)
        self.assertEqual("passed", record["status"])
        self.assertIn("list > opens (a.spec.ts:3): not visible", send.await_args.args[0])

    async def test_failures_stop_after_the_fix_turns(self):
        self.change_ui()
        record, send, runs = await self.check(*[FAILED] * 5)
        self.assertEqual("failed", record["status"])
        self.assertEqual(ui_tests.FIX_TURNS, send.await_count)
        self.assertEqual(ui_tests.FIX_TURNS + 1, runs.await_count)

    async def test_a_run_that_cannot_start_is_raised_once(self):
        self.change_ui()
        record, send, _ = await self.check(*[RuntimeError("port in use")] * 5)
        self.assertEqual("not_run", record["status"])
        self.assertEqual(1, send.await_count)
        self.assertIn("never a reason to return blocked", ui_tests.review_note(self.ctx.variables))

    async def test_a_missing_test_is_asked_for_once(self):
        self.change_ui(test=False)
        record, send, _ = await self.check(*[PASSED] * 5)
        self.assertEqual(["web/src/List.tsx"], record["untested"])
        self.assertEqual(1, send.await_count)
        self.assertIn("Fixed it.", ui_tests.summary(self.ctx.variables))

    async def test_new_screenshots_are_committed_and_shown(self):
        self.change_ui()

        async def run(*args):
            self.write("web/e2e/list.spec.ts-snapshots/list-darwin.png", png())
            return FAILED if runs.await_count == 1 else PASSED

        send = AsyncMock()
        with patch.object(ui_tests, "_playwright", AsyncMock(side_effect=run)) as runs:
            record = await ui_tests.check(self.ctx, send)
        self.assertEqual("passed", record["status"])
        self.assertEqual(2, runs.await_count)
        send.assert_not_awaited()
        self.assertEqual("", git(self.root, "status", "--porcelain"))
        self.assertEqual("Add Playwright screenshots", git(self.root, "log", "-1", "--format=%s"))
        self.assertEqual(["01-list-darwin.png"], [a["filename"] for a in ui_tests.attachments(self.ctx.variables)])
        item, = ui_tests.gallery(self.ctx.variables, "run-1")[0]["items"]
        self.assertTrue((self.data / "ux-evidence" / item["path"]).is_file())

    async def test_no_test_code_runs_without_a_sandbox(self):
        self.change_ui()
        with patch.object(ui_tests.shutil, "which", side_effect=lambda name: None if name == "sandbox-exec" else "/bin/" + name):
            record = await ui_tests.check(self.ctx, AsyncMock(return_value="ok"))
        self.assertEqual("not_run", record["status"])
        self.assertIn("sandbox-exec", record["lines"][0])

    @unittest.skipUnless(shutil.which("sandbox-exec"), "needs the macOS sandbox")
    def test_sandbox_reaches_only_this_machine_and_not_orch(self):
        # 192.0.2.1 is reserved for documentation, so nothing real is contacted if the sandbox fails.
        code = ("import json, socket, sys\n"
                "def reach(host, port):\n"
                "    try: socket.create_connection((host, port), 2).close(); return 'connected'\n"
                "    except PermissionError: return 'blocked'\n"
                "    except OSError as exc: return type(exc).__name__\n"
                "print(json.dumps([reach('127.0.0.1', int(sys.argv[1])), reach('127.0.0.1', int(sys.argv[2])), reach('192.0.2.1', 443)]))\n")
        with socket.create_server(("127.0.0.1", 0)) as other, socket.create_server(("127.0.0.1", 0)) as orch:
            ports = [str(server.getsockname()[1]) for server in (other, orch)]
            command = ui_tests.sandboxed([sys.executable, "-c", code, *ports], [self.root], int(ports[1]))
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        self.assertEqual(["connected", "blocked", "blocked"], json.loads(result.stdout or "null"), result.stderr)

    def test_report_lists_unexpected_results_only(self):
        def spec(title, status, **result):
            return {"title": title, "file": "a.spec.ts", "line": 3,
                    "tests": [{"status": status, "projectName": "phone", "results": [result]}]}
        report = {"stats": {"expected": 1, "unexpected": 1, "flaky": 1}, "errors": [], "suites": [
            {"title": "a.spec.ts", "file": "a.spec.ts", "specs": [spec("works", "expected")], "suites": [
                {"title": "list", "specs": [spec("opens", "unexpected", error={"message": "\x1b[31mnot visible\x1b[0m"},
                                                 attachments=[{"contentType": "image/png", "path": "/x/diff.png"}])]}]}]}
        result = ui_tests.read_report(report)
        self.assertEqual((2, 1), (result["passed"], result["failed"]))
        self.assertEqual([{"test": "list > opens [phone]", "file": "a.spec.ts:3", "error": "not visible"}], result["failures"])
        self.assertEqual(["/x/diff.png"], result["images"])


if __name__ == "__main__":
    unittest.main()
