"""Playwright tests that Orch runs itself after an agent changes UI files.

A skill alone cannot promise that agents test what they draw, so the promise is
split in two. The ``playwright-tests`` skill (``orchestrator/skills.py``) goes to
every agent that may edit the task checkout and says how to write the tests.
``check`` then runs the repository's Playwright tests after each such agent hands
off, before anyone reviews the work:

- No UI source changed since the task baseline: nothing runs.
- Tests fail, cannot start, or no Playwright test came with a visual change: the
  same agent gets the reason, at most ``FIX_TURNS`` times for one handoff. A run
  that cannot start and a missing test are raised only once each.
- After that the run continues with a plain record of what happened. This module
  never blocks, fails or loops a workflow; the reviewer and the person decide.

``toHaveScreenshot`` writes a missing screenshot and fails that first time. Orch
commits the new files and runs the tests once more, so agents never need a
browser, which cannot start in the Codex macOS sandbox. New and changed
screenshots go to the next reviewer as images and to the person's gallery.

Test code is written by agents, so it runs under a macOS sandbox profile: writes
only to the checkout and temporary folders, network only to this machine, and
never to Orch's own API. Without ``sandbox-exec`` the tests are reported as not
run. The browser for the repository's Playwright version is installed by a clean
copy of that version, not by the repository's own.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from orchestrator.processes import stop_process_group

SKILL = "playwright-tests"
RECORD = "_ui_tests"
FIX_TURNS = 2
RUN_SECONDS = 600
MAX_CONFIGS = 3
MAX_IMAGES = 12
MAX_FAILURES = 10
PORT_VARIABLE = "ORCH_UI_PORT"

# Files that decide what a screen looks like: a change here should come with a test.
VISUAL_FILE = re.compile(r"\.(tsx|jsx|vue|svelte|css|scss|sass|less|html?)$")
SCRIPT_FILE = re.compile(r"\.[cm]?[jt]s$")
NOT_APP_SOURCE = re.compile(r"(^|/)(design|design-system|docs|node_modules|__tests__|__snapshots__)/"
                            r"|\.(test|spec|stories|config|d)\.[cm]?[jt]sx?$")
CONFIG_FILE = re.compile(r"(^|/)playwright\.config\.[cm]?[jt]s$")
PLAYWRIGHT_IMPORT = re.compile(r"""['"](@playwright/test|playwright/test)['"]""")
_VERSION = re.compile(r"^\d+\.\d+\.\d+(-[A-Za-z0-9.-]+)?$")
_browser_lock = asyncio.Lock()


def orch_of(ctx):
    return getattr(getattr(getattr(ctx, "registry", None), "task_service", None), "orch", None)


def skill_text(orch=None) -> str:
    """The skill as agents receive it. A project's own skills/*.toml can replace the built-in."""
    from orchestrator.skills import create_default_registry
    skill = orch.skills.get(SKILL) if getattr(orch, "skills", None) else None
    return "\n\n" + (skill or create_default_registry().get(SKILL)).build_prompt({})


# Single-agent tasks have no handoff for Orch to check, so the person runs the tests.
CHAT_NOTE = (
    "\nThis is a single-agent task, so Orch does not run the tests for you. Give the person the exact command to run "
    "them, and say plainly that they have not been run."
)


async def _git(root, *args: str) -> str:
    from orchestrator.workflows.merge_request import _run
    return await _run(str(root), "git", *args)


def _uses_playwright(path: Path) -> bool:
    try:
        return bool(PLAYWRIGHT_IMPORT.search(path.read_text(errors="replace")))
    except OSError:
        return False


def app_files(root: Path, files: list[str]) -> list[str]:
    """Changed files that belong to the app's UI, leaving out tests, designs and docs."""
    from orchestrator.workflows.capture import UI_FILE
    return [f for f in files if UI_FILE.search(f) and not NOT_APP_SOURCE.search(f)
            and (VISUAL_FILE.search(f) or SCRIPT_FILE.search(f)) and not _uses_playwright(root / f)]


def test_files(root: Path, files: list[str]) -> list[str]:
    """Changed Playwright test files, recognised by what they import."""
    return [f for f in files if (SCRIPT_FILE.search(f) or VISUAL_FILE.search(f))
            and not CONFIG_FILE.search(f) and _uses_playwright(root / f)]


async def _configs(root: Path, changed: list[str]) -> list[Path]:
    """Folders with a Playwright config, nearest to the changed files first."""
    listed = (await _git(root, "ls-files", "--cached", "--others", "--exclude-standard")).splitlines()
    folders = sorted({str(Path(f).parent) for f in listed if CONFIG_FILE.search(f) and (root / f).is_file()})
    near = [f for f in folders if f == "." or any(c.startswith(f + "/") for c in changed)]
    return [root / f for f in (near or folders)[:MAX_CONFIGS]]


def _module(folder: Path, root: Path) -> Path | None:
    """The @playwright/test package the folder resolves to, within the checkout."""
    for parent in [folder, *folder.parents]:
        module = parent / "node_modules" / "@playwright" / "test"
        if (module / "package.json").is_file():
            return module
        if parent == root:
            break
    return None


async def _browser(data_dir: Path, version: str) -> None:
    """Install the Chromium this Playwright version expects, once. Raises RuntimeError."""
    from orchestrator.workflows.playwright_tools import READY_MARKER, TOOLS_DIR, _command
    folder = data_dir / TOOLS_DIR.parent / f"playwright-{version}"
    async with _browser_lock:
        if (folder / READY_MARKER).is_file():
            return
        npm = shutil.which("npm")
        if not npm:
            raise RuntimeError("npm is not on the orchestrator's PATH")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "package.json").write_text(json.dumps({"name": "orch-playwright-browser", "private": True}) + "\n")
        await _command(folder, npm, "install", f"playwright@{version}")
        await _command(folder, str(folder / "node_modules" / ".bin" / "playwright"), "install", "chromium")
        (folder / READY_MARKER).write_text("ok\n")


def sandbox_profile(writable: list[Path], blocked_port: int) -> str:
    allowed = " ".join(f"(subpath {json.dumps(str(p))})" for p in writable)
    # "local ip" also matches outgoing connections, so it may only allow listening. The system's
    # DNS socket is closed because lookups would reach the internet; "localhost" still resolves.
    return ("(version 1)(allow default)"
            "(deny file-write*)"
            f'(allow file-write* {allowed} (regex #"^/dev/"))'
            "(deny network*)"
            '(allow network-bind network-inbound (local ip "localhost:*"))'
            '(allow network-outbound (remote ip "localhost:*"))'
            "(allow network* (remote unix-socket) (local unix-socket))"
            '(deny network-outbound (literal "/private/var/run/mDNSResponder"))'
            f'(deny network-outbound (remote ip "localhost:{int(blocked_port)}"))')


def sandboxed(args: list[str], writable: list[Path], blocked_port: int) -> list[str] | None:
    """The command under a macOS sandbox, or None where that is not available."""
    tool = shutil.which("sandbox-exec")
    return [tool, "-p", sandbox_profile(writable, blocked_port), *args] if tool else None


def _clean(text: Any) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", str(text or "")).strip()


def read_report(report: dict[str, Any]) -> dict[str, Any]:
    """Counts, failures and failure images from Playwright's JSON report."""
    failures, images = [], []

    def walk(suite, trail):
        title = suite.get("title") or ""
        trail = [*trail, title] if title and title != suite.get("file") else trail
        for spec in suite.get("specs") or []:
            for test in spec.get("tests") or []:
                if test.get("status") != "unexpected":
                    continue
                last = (test.get("results") or [{}])[-1]
                error = (last.get("error") or {}).get("message") or (last.get("errors") or [{}])[0].get("message")
                project = test.get("projectName")
                failures.append({"test": " > ".join([*trail, spec.get("title") or ""]) + (f" [{project}]" if project else ""),
                                 "file": f"{spec.get('file')}:{spec.get('line')}", "error": _clean(error)[:1500]})
                images.extend(a["path"] for a in last.get("attachments") or []
                              if a.get("path") and a.get("contentType") == "image/png")
        for child in suite.get("suites") or []:
            walk(child, trail)

    for suite in report.get("suites") or []:
        walk(suite, [])
    stats = report.get("stats") or {}
    return {"passed": int(stats.get("expected") or 0) + int(stats.get("flaky") or 0),
            "failed": int(stats.get("unexpected") or 0), "failures": failures, "images": images,
            "errors": [_clean(e.get("message"))[:1500] for e in report.get("errors") or []]}


async def _playwright(folder: Path, root: Path, module: Path, scratch: Path, api_port: int) -> dict[str, Any]:
    """One run of the folder's Playwright tests. Raises RuntimeError when nothing could run."""
    from orchestrator.agents.base import agent_environment
    from orchestrator.workflows.ux_evidence import _free_port
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node is not on the orchestrator's PATH")
    out = scratch / uuid.uuid4().hex[:8]
    out.mkdir()
    report = out / "report.json"
    # macOS browsers also use the per-user folder that holds the default temporary directory.
    writable = [root, scratch, Path(tempfile.gettempdir()).resolve()]
    command = sandboxed([node, str(module / "cli.js"), "test", "--reporter=json", f"--output={out / 'results'}"],
                        writable, api_port)
    if command is None:
        raise RuntimeError("sandbox-exec is not available on this machine, and Orch does not run test code without it")
    # An unused port, so a test never opens a dev server that shows another checkout.
    env = {**agent_environment(), "PLAYWRIGHT_JSON_OUTPUT_NAME": str(report), "PLAYWRIGHT_JSON_OUTPUT_FILE": str(report),
           "PLAYWRIGHT_HTML_OPEN": "never", PORT_VARIABLE: str(_free_port()), "TMPDIR": str(scratch)}
    proc = await asyncio.create_subprocess_exec(
        *command, cwd=str(folder), env=env, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        output, _ = await asyncio.wait_for(proc.communicate(), RUN_SECONDS)
    except TimeoutError as exc:
        raise RuntimeError(f"the tests did not finish within {RUN_SECONDS // 60} minutes") from exc
    finally:
        await stop_process_group(proc)
    try:
        result = read_report(json.loads(report.read_text()))
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise RuntimeError(_clean(output.decode(errors="replace"))[-1500:] or "Playwright wrote no report") from exc
    if not result["failed"] and (result["errors"] or not result["passed"]):
        raise RuntimeError("\n".join(result["errors"]) or "Playwright found no tests to run")
    return result


async def _pngs(root: Path) -> set[str]:
    names = await _git(root, "ls-files", "-z", "--others", "--exclude-standard", "--", "*.png")
    return {n for n in names.split("\0") if n}


async def run_tests(root: Path, folder: Path, scratch: Path, data_dir: Path, api_port: int) -> dict[str, Any]:
    """Run one folder's tests, committing screenshots taken for the first time.

    Returns status passed, failed or not_run, with a reason for not_run."""
    name = str(folder.relative_to(root))
    try:
        module = _module(folder, root)
        if module is None:
            raise RuntimeError(f"@playwright/test is not installed in {name}. Install the declared dependencies there")
        version = str(json.loads((module / "package.json").read_text()).get("version"))
        if not _VERSION.match(version):
            raise RuntimeError("the installed @playwright/test has no usable version")
        await _browser(data_dir, version)
        before = await _pngs(root)
        result = await _playwright(folder, root, module, scratch, api_port)
        created = sorted(await _pngs(root) - before)
        if created:
            await _git(root, "add", "--", *created)
            await _git(root, "commit", "--no-verify", "-m", "Add Playwright screenshots", "--", *created)
            # The first run always fails on a new screenshot. The second one decides.
            result = await _playwright(folder, root, module, scratch, api_port)
        return {"folder": name, "status": "failed" if result["failed"] else "passed", "created": created, **result}
    except (OSError, RuntimeError, ValueError) as exc:
        return {"folder": name, "status": "not_run", "reason": str(exc).strip()[:2000]}


def _store(ctx, root: Path, runs: list[dict], changed: list[str]) -> tuple[str | None, list[dict]]:
    """Copy new, changed and failing screenshots to the run's evidence folder."""
    from orchestrator.attachments import AttachmentService
    from orchestrator.workflows.ux_evidence import EVIDENCE_DIR, data_dir
    failing = [Path(p) for run in runs for p in run.get("images") or []]
    saved = [root / f for f in changed if f.endswith(".png")]
    target = data_dir(ctx) / EVIDENCE_DIR / ctx.run_id / uuid.uuid4().hex[:8]
    shots: list[dict] = []
    for path in [*failing, *saved]:
        if len(shots) >= MAX_IMAGES:
            break
        if path.is_symlink() or not path.is_file():
            continue
        try:
            media, width, _ = AttachmentService.validate_image(path)
        except ValueError:
            continue
        if not width or media != "image/png":
            continue
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", path.stem).strip("-.")[:90] or "screenshot"
        file = f"{len(shots) + 1:02d}-{name}.png"
        target.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(path, target / file)
        (target / file).chmod(0o600)
        shots.append({"file": file, "path": str(target / file), "media_type": media, "width": width,
                      "bytes": (target / file).stat().st_size, "screen": path.stem,
                      "state": "failed" if path in failing else None})
    return (target.name if shots else None), shots


def _run_lines(runs: list[dict]) -> list[str]:
    lines = []
    for run in runs:
        where = f" in {run['folder']}" if run["folder"] != "." else ""
        if run["status"] == "not_run":
            lines.append(f"Playwright tests{where} could not run: {run['reason']}")
            continue
        lines.append(f"Playwright tests{where}: {run['passed']} passed, {run['failed']} failed.")
        for failure in run["failures"][:MAX_FAILURES]:
            lines.append(f"- {failure['test']} ({failure['file']}): {failure['error']}")
        if run.get("created"):
            lines.append("Orch took and committed these new screenshots: " + ", ".join(run["created"]))
    return lines


def _request(record: dict, raised: set[str]) -> str | None:
    """What to ask the implementing agent for, or None when there is nothing (new) to ask."""
    asks = []
    if record["status"] == "failed":
        asks.append("Fix the cause of each failure. Change a test or replace a saved screenshot only when the "
                    "task intends the new behaviour, and say which and why.")
    elif record["status"] == "not_run" and "not_run" not in raised:
        raised.add("not_run")
        asks.append("Fix what stopped the tests if the cause is in this checkout, such as missing dependencies, the "
                    "Playwright config or its webServer command. Otherwise say what is missing.")
    if record["untested"] and "untested" not in raised:
        raised.add("untested")
        asks.append("These changed files affect what people see, but the task adds or changes no Playwright test: "
                    + ", ".join(record["untested"][:20]) + ". Add or update one, or give the reason none is needed.")
    if not asks:
        return None
    return ("Orch checked your UI changes before review.\n\n" + "\n".join(record["lines"]) + "\n\n" + "\n".join(asks)
            + "\n\nFollow the Playwright rules from your assignment. Commit your changes, then end with the same "
              "kind of result as before, covering the whole assignment.")


async def _inspect(ctx, root: Path, scratch: Path) -> dict[str, Any] | None:
    from orchestrator.workflows.capture import changed_files
    from orchestrator.workflows.ux_evidence import data_dir
    baseline = ctx.variables.get("task_baseline")
    changed = await changed_files(str(root), baseline)
    ui = app_files(root, changed or [])
    if not ui:
        return None
    api_port = getattr(getattr(orch_of(ctx), "config", None), "api_port", None) or 8420
    folders = await _configs(root, ui)
    runs = [await run_tests(root, folder, scratch, data_dir(ctx), api_port) for folder in folders]
    changed = await changed_files(str(root), baseline) or changed
    states = {run["status"] for run in runs}
    status = ("failed" if "failed" in states else "not_run" if "not_run" in states or not runs else "passed")
    untested = [] if test_files(root, changed) else [f for f in ui if VISUAL_FILE.search(f)]
    folder, shots = await asyncio.to_thread(_store, ctx, root, runs, changed)
    return {"status": status, "commit": (await _git(root, "rev-parse", "HEAD")).strip(), "untested": untested,
            "lines": _run_lines(runs) or ["This repository has no Playwright config, so no UI test ran."],
            "folder": folder, "screenshots": shots}


async def check(ctx, send) -> dict[str, Any] | None:
    """Run the UI tests for the task checkout and let the agent that edited it fix problems.

    ``send`` gives that agent one more turn in the same thread and returns its summary, or None
    when the turn did not finish. The outcome is kept in the run variables for reviewers."""
    root = ctx.variables.get("task_worktree")
    if not root or not ctx.variables.get("task_baseline"):
        return None
    root = Path(root).resolve()
    record, raised, reply = None, set(), ""
    scratch = Path(tempfile.mkdtemp(prefix="orch-ui-tests-")).resolve()
    try:
        for turn in range(FIX_TURNS + 1):
            record = await _inspect(ctx, root, scratch)
            if record is None:
                break
            record["reply"] = reply
            message = _request(record, raised) if turn < FIX_TURNS else None
            if not message:
                break
            answer = await send(message)
            if answer is None:
                break
            reply = answer
    except (OSError, RuntimeError, ValueError) as exc:
        record = {"status": "not_run", "commit": None, "untested": [], "folder": None, "screenshots": [],
                  "reply": reply, "lines": [f"Orch could not run the Playwright tests: {exc}"]}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    ctx.variables[RECORD] = record
    return record


def summary(variables: dict[str, Any]) -> str:
    """What reviewers and people are told, or "" when the task changed no UI."""
    record = variables.get(RECORD)
    if not record:
        return ""
    lines = ["UI tests run by Orch" + (f" on commit {record['commit'][:12]}" if record.get("commit") else "") + ":",
             *record["lines"]]
    if record["untested"]:
        lines.append("No Playwright test was added or changed for: " + ", ".join(record["untested"][:20]))
    if record.get("reply") and (record["untested"] or record["status"] != "passed"):
        lines.append("The implementer's last reply: " + record["reply"][:1500])
    if record["screenshots"]:
        lines.append("New, changed and failing screenshots: " + ", ".join(s["file"] for s in record["screenshots"]))
    return "\n".join(lines)


REVIEW = (
    "\n\n{summary}\n\nOrch ran these tests itself, so treat the result as evidence. Request changes for failing tests. "
    "When a visual change has no test, request one unless the implementer's reason holds. Tests that could not run and "
    "missing screenshots are not findings and never a reason to return blocked: review the source and say which visual "
    "checks remain. Attached screenshots are the ones this task added, changed or broke. Open each one and check for "
    "clipped or overlapping content, sideways scrolling, legibility in light and dark, and that a replaced screenshot "
    "shows an intended change."
)


def review_note(variables: dict[str, Any]) -> str:
    text = summary(variables)
    return REVIEW.replace("{summary}", text) if text else ""


def attachments(variables: dict[str, Any]) -> list[dict]:
    """The record's screenshots as native image inputs for a reviewer's turn."""
    record = variables.get(RECORD) or {}
    return [{"attachment_id": f"ui-tests-{shot['file']}", "filename": shot["file"], "media_type": shot["media_type"],
             "byte_count": shot["bytes"], "path": shot["path"], "width": shot["width"], "step_evidence": True}
            for shot in record.get("screenshots") or [] if Path(shot["path"]).is_file()]


def gallery(variables: dict[str, Any], run_id: str) -> list[dict]:
    """The same screenshots as a gallery option for human nodes."""
    record = variables.get(RECORD) or {}
    if not record.get("screenshots"):
        return []
    return [{"type": "screenshots", "node": "ui-tests", "status": "captured", "reason": "", "commit": record.get("commit"),
             "url": None, "items": [{"file": s["file"], "path": f"{run_id}/{record['folder']}/{s['file']}",
                                     "screen": s["screen"], "state": s["state"], "viewport": None, "theme": None,
                                     "width": s["width"]} for s in record["screenshots"]]}]
