"""Screenshot capture as a graph node kind ("capture").

A capture node asks the QA agent to screenshot the changed UI at 400px and
1280px wide, in light and dark themes, from a disposable copy of the task
commit (``UXCaptureStep``). It prefers a test instance already running for the
task worktree. It is skipped when the task diff touches no UI files.

The next agent node receives the screenshots as image inputs, and human nodes
show them in a gallery. When the node's instructions name design screens
(``design/<slug>/screens/*.html``), QA also renders those static files at the
same widths, and ``add_visual_review`` tells the following reviewer to compare
each pair. The task interviewer adds such a node to visual UI work. The
orchestrator installs a shared copy of Playwright with Chromium first
(``playwright_tools``) and QA always loads it by absolute path. QA works in a
fresh detached checkout without node_modules, so a Playwright in the task
worktree would not load there, and the target repository stays untouched. Only
when that install fails does the node return ``blocked`` with the reason, once;
later visits report it without asking QA, until a person restarts the run. Either way the run continues along the node's route, and reviewers judge
from source.

``insert_capture`` adds a capture node between two nodes. The seeded graphs use
it, and ``adopt`` uses it once on stored copies of those graphs.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

from orchestrator.workflows.steps import Step, StepResult

CAPTURE_STATUSES = ["done", "blocked"]
CAPTURE_LIMIT = 12
CAPTURE_PROFILE = "qa"
# Files whose changes can alter what a person sees.
UI_FILE = re.compile(r"(^|/)(web|frontend|ui|static|templates|public|components|pages)/"
                     r"|\.(tsx|jsx|vue|svelte|css|scss|sass|less|html?)$")

GRAPH_CAPTURE_MESSAGE = (
    'Capture screenshots of the changed UI for review. You work in a disposable detached copy '
    'of the task commit: {capture_checkout}\n'
    'This assignment is browser capture. It overrides your general QA rules against installing '
    'dependencies and browser work: start the app, drive it with Playwright, and install the '
    'app\'s missing declared dependencies into this copy when needed. Local network access is '
    'enabled for this turn, so binding 127.0.0.1 ports is allowed.\n'
    'Request: {task_description}\nChanged UI files:\n{capture_files}\n\n'
    'What to capture:\n{capture_focus}\n\n'
    '1. {capture_playwright}\n'
    '2. {capture_target}\n'
    '3. Capture PNG screenshots of the affected screens (height 900, full page). Use the widths, '
    'themes and states What to capture names; when it names none, use 400px and 1280px wide, each '
    'in the light and the dark color scheme (Playwright colorScheme). Include empty, loading or '
    'error states only when reachable without editing code. When axe-core is available, run it on '
    'the same pages.\n'
    '4. When What to capture names design screens (static HTML files under a design/<slug>/screens/ '
    'folder), open each one directly as a file:// URL without starting anything, at the same width '
    'and theme as its app screenshot, and save it as design-<design file name without .html>-<width>-<theme>.png so '
    'the reviewer can compare the two side by side.\n'
    '5. Save at most {capture_limit} PNG files in {capture_dir}, named '
    '<screen>-<state>-<width>-<theme>.png.\n'
    'When a named song, record or data set is not available, capture the same screens and states '
    'with the closest available data and say what differs in reason. Never return without running '
    'the capture runner.\n'
    'Take click, focus and wait_for selectors from the app\'s own source ([data-testid] first, then roles, '
    'aria-labels, text and other data attributes), never from the design HTML: design class names usually do not exist in the app, '
    'and CSS modules rename classes (use [class*="name"] for those). When unsure, add a shot whose '
    'evaluate step returns a short outline of the DOM, and write the selectors from that.\n'
    '6. When What to capture asks for measured values, take each with an evaluate step and report it '
    'in measurements. Before you finish, check the runner output: shots of different states must '
    'differ, and every state, design screen and measurement asked for must be there.\n'
    '7. Stop every process you started before you finish.\n'
    'Do not edit or commit tracked files, run tests, typecheck or lint, or push. Spend little '
    'effort on setup, but judge the app as not starting only after the capture runner failed to '
    'reach it, and then report unavailable with the exact command, the runner error and the end '
    'of the server log.\n'
    'Return status playwright_missing only when no Playwright loads at all.\n'
    'Return ONLY JSON: status (captured, unavailable or playwright_missing), reason, url, '
    'screenshots (array of {{file, screen, state, viewport, theme}}), accessibility (array of '
    '{{rule, impact, target, summary}}, empty when not run), measurements (array of {{name, value}}, '
    'empty when none were asked for), commands (array of commands run).'
)
START_APP = (
    'Find how to run the UI locally from repository instructions and command definitions (use '
    'make help when available). Prefer a mock or demo mode the repository documents for screenshots, '
    'because it needs no backend and shows sample data. Install missing declared dependencies only with repository '
    'setup commands into ignored directories inside this copy. Pick the dev server command, bound '
    'to 127.0.0.1 on port {capture_port}, for the capture runner to start. Use isolated temporary '
    'data; never the developer\'s live services, data or configuration.'
)
SHARED_PLAYWRIGHT = (
    'Take the screenshots only with the orchestrator\'s capture runner, as described under How to '
    'take the screenshots below. It uses the Playwright the orchestrator installed ({module}) and '
    'works even when the checkout has no node_modules. Do not install Playwright or browsers, do '
    'not add them to the repository, and do not write your own Playwright script. This applies '
    'only to Playwright: the app\'s own declared dependencies may be installed into this copy '
    'when they are missing.'
)
LIVE_BACKEND = (
    'The repository\'s main checkout ({main}) is already running these local servers:\n{servers}\n'
    'First look for a mock or demo mode the repository documents (make help, Makefile comments, '
    'README files): when it shows the changed screens, use it and ignore these servers. Otherwise the '
    'changed screens need real data, so do not start a backend. Start only the UI dev server '
    'from this copy and point it at the running backend with the repository\'s own settings '
    '(environment variables or the proxy target in its dev server config). Do not screenshot the '
    'main checkout\'s own UI server: it shows the old code. Find existing records to open with plain '
    'GET requests to the backend (curl). This is the developer\'s live data, so only read it: the '
    'capture runner blocks every non-GET request the page makes, and a state that needs a save shows '
    'the unsaved result, which you say in reason. That backend runs the main checkout\'s code, so '
    'backend changes in this task are not visible. Install missing declared dependencies only with '
    'repository setup commands into ignored directories inside this copy. Pick the UI dev server '
    'command, bound to 127.0.0.1 on port {capture_port}, with the environment it needs to reach that '
    'backend, for the capture runner to start.'
)
RUNNING_INSTANCE = (
    'A test instance of this worktree is already running at {url}. Open it instead of starting '
    'the app. If it does not show the change (it may predate the latest commit), start the app '
    'yourself: '
)

SCREENSHOT_REVIEW = (
    '\n\nScreenshots from the capture step are attached as images when the app could run; the '
    'capture result in your context says which. Check each for overlapping or clipped content, '
    'horizontal scrolling at 400px, contrast and legibility in both light and dark themes, and '
    'use of design-system/ tokens and components instead of raw colors and sizes. Name the '
    'screenshot file for each visual finding. If capture was skipped or unavailable, say so and '
    'list the visual checks that remain.'
)
DEFAULT_FOCUS = ('The screens and states the request and the changed UI files concern.')
# Appended to the review that follows a capture node in an interviewer-built graph.
DESIGN_COMPARE = (
    '\n\nWhen design-*.png screenshots are attached, compare each with the app screenshot of the same '
    'screen, state, width and theme: layout and alignment, the order and grouping of controls, '
    'spacing, copy and states. Judge the design\'s intent, not pixel parity. Report every material '
    'difference as a required finding that names both files, unless the task names that difference '
    'as an intended change. Where the task text and the design disagree and the task does not call '
    'it an override, the design wins: request the change rather than leaving a note.'
)
VISUAL_REVIEW = SCREENSHOT_REVIEW + DESIGN_COMPARE


async def changed_files(root: str | None, baseline: str | None) -> list[str] | None:
    """Files changed since the task baseline, or None when that cannot be told."""
    from orchestrator.workflows.merge_request import _run
    if not root or not baseline:
        return None
    try:
        names = await _run(root, "git", "diff", "--name-only", f"{baseline}..HEAD")
    except (OSError, RuntimeError):
        return None
    return [name.strip() for name in names.splitlines() if name.strip()]


async def changed_ui_files(root: str | None, baseline: str | None) -> list[str] | None:
    """UI files changed since the task baseline, or None when that cannot be told."""
    files = await changed_files(root, baseline)
    return None if files is None else [name for name in files if UI_FILE.search(name)]


async def instance_url(ctx, root: str | None) -> str | None:
    """URL of a running test instance for the task worktree, if there is one."""
    orch = getattr(getattr(ctx.registry, "task_service", None), "orch", None)
    instances = getattr(orch, "test_instances", None)
    if not instances or not root:
        return None
    paths = {str(root), str(Path(root).resolve())}
    for wid in list(instances.items):
        workspace = await ctx.store.workspace_record(wid)
        if workspace and workspace["path"] in paths:
            status = instances.status(wid)
            if status.get("state") == "running" and status.get("url"):
                return status["url"]
    return None


async def _output(*args: str) -> str:
    """Stdout of a short local command, or "" when it fails or hangs."""
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.DEVNULL,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 15)
        return out.decode(errors="replace")
    except (OSError, TimeoutError):
        return ""


def _fields(text: str) -> dict[str, dict[str, list[str]]]:
    """lsof -F output as {pid: {field letter: [values]}}."""
    found: dict[str, dict[str, list[str]]] = {}
    pid = None
    for line in text.splitlines():
        if line[:1] == "p":
            pid = line[1:]
            found.setdefault(pid, {})
        elif pid and line[:1] in {"c", "n"}:
            found[pid].setdefault(line[0], []).append(line[1:])
    return found


async def main_servers(root: str | None) -> tuple[Path | None, list[dict]]:
    """Listening local servers started from the repository's main checkout, for capture to reuse.

    An app whose screens need real records (an analyzed song, a signed-in account) cannot show
    them from an empty test backend, so capture points the task's UI at the developer's running
    backend and the runner blocks writes. Returns (main checkout, [{port, url, folder, command}])."""
    if not root:
        return None, []
    common = (await _output("git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir")).strip()
    if not common or Path(common).name != ".git":
        return None, []
    main = Path(common).parent.resolve()
    if main == Path(root).resolve():
        return main, []
    listening = _fields(await _output("lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fpcn"))
    if not listening:
        return main, []
    cwds = _fields(await _output("lsof", "-a", "-p", ",".join(listening), "-d", "cwd", "-Fpn"))
    servers = []
    for pid, info in listening.items():
        cwd = Path((cwds.get(pid, {}).get("n") or [""])[0])
        if not cwd.is_absolute() or not cwd.is_relative_to(main):
            continue
        for address in sorted(set(info.get("n") or [])):
            host, _, port = address.rpartition(":")
            if not port.isdigit() or any(s["port"] == int(port) for s in servers):
                continue
            servers.append({"port": int(port), "folder": str(cwd.relative_to(main)) or ".",
                            "command": (info.get("c") or ["?"])[0],
                            "url": f"http://{'localhost' if host == '[::1]' else '127.0.0.1'}:{port}"})
    return main, sorted(servers, key=lambda s: s["port"])


DESIGN_SCREEN = re.compile(r"design/[\w.-]+/screens/([\w.-]+)\.html")
MEASURE_WORDS = re.compile(r"\b(measure|measured|measurements?|bounding box(es)?)\b", re.I)
RECAPTURE_LIMIT = 1
# Told to every agent node that receives a capture, so bad screenshots go back to capture.
RECAPTURE_HINT = (
    '\n\nIf the screenshots from {node} are missing, show the wrong state, or lack a design '
    'reference or measurement you need, and the code itself needs no change, return status blocked '
    'with "next": "{node}" in the result block and say exactly what to retake. That capture then runs '
    'again on the same commit, once; the implementer is not involved.'
)
NO_CAPTURE_HINT = (
    '\n\nThere are no usable screenshots from {node}. That never blocks this step: do not return blocked or '
    'request changes because of it. Judge from source and list the visual checks that remain for the developer.'
)
DECIDE_FROM_SOURCE = (
    'No better screenshots will come from {node}. Missing or incomplete screenshots do not block this review. '
    'Decide now from the source and the evidence you have, and list the visual checks that remain for the '
    'developer. Request changes only for problems in the code.'
)


def recapture_available(variables: dict, node: str, capture: dict) -> bool:
    """Whether a reviewer may still send this capture back: it took screenshots and has a retake left."""
    used = (variables.get("_recaptures") or {}).get(f"{node}:{capture.get('commit') or ''}", 0)
    return capture.get("status") == "captured" and used < RECAPTURE_LIMIT


def capture_hint(upstream: list[str], results: dict[str, Any]) -> str:
    return "".join((RECAPTURE_HINT if capture.get("status") == "captured" else NO_CAPTURE_HINT).format(node=nid)
                   for nid, capture in _captures(upstream, results))


def capture_wait(variables: dict, upstream: list[str], results: dict[str, Any], target: str | None) -> str | None:
    """The follow-up for a reviewer blocked on a capture that cannot run again, or None."""
    target = (target or "").strip()
    capture = dict(_captures(upstream, results)).get(target)
    if capture is None or recapture_available(variables, target, capture):
        return None
    return DECIDE_FROM_SOURCE.format(node=target)


def request_recapture(variables: dict, source: str, target: str, reason: str, commit: str | None,
                      *, extra: int = 0) -> dict | None:
    """Variable updates that send the run back to capture node ``target``, or None past the limit.

    Counted per capture node and commit. Recovery passes extra=1 so it gets one try of its own
    after the graph's loops are spent. Recapture steps don't use the run's step budget."""
    key = f"{target}:{commit or ''}"
    counts = dict(variables.get("_recaptures") or {})
    if counts.get(key, 0) >= RECAPTURE_LIMIT + extra:
        return None
    counts[key] = counts.get(key, 0) + 1
    return {"_recaptures": counts, "_budget_exempt": True,
            "_recapture": {**(variables.get("_recapture") or {}), target: {"from": source, "reason": reason}}}


def capture_upstream(step, variables: dict) -> list[tuple[str, dict]]:
    """Capture nodes that feed a graph step, with their latest capture result."""
    return list(_captures(getattr(step, "upstream", None) or [], variables.get("_graph") or {}))


def problems(capture: dict, focus: str) -> list[str]:
    """What a captured result is missing compared with what the node asked for."""
    if capture.get("status") != "captured":
        return []
    found = []
    shots = capture.get("screenshots") or []
    seen: dict[bytes, str] = {}
    for shot in shots:
        try:
            data = Path(shot["path"]).read_bytes()
        except OSError:
            continue
        if data in seen and str(shot["file"]).startswith("design-") == seen[data].startswith("design-"):
            found.append(f"{shot['file']} is byte-identical to {seen[data]}, so its state was not reached "
                         "(focus the component before pressing keys and wait_for the new state).")
        seen.setdefault(data, str(shot["file"]))
        if shot.get("clipped"):
            found.append(f"{shot['file']} cuts off {', '.join(shot['clipped'])} (a scroll box hides part of it): "
                         "take that shot with \"selector\" set to the element so the runner scrolls to it.")
    files =" ".join(str(shot.get("file") or "") for shot in shots)
    missing = sorted({name for name in DESIGN_SCREEN.findall(focus) if f"design-{name}" not in files})
    if missing:
        found.append("No design reference screenshot for " + ", ".join(missing)
                     + " (save each as design-<design file name without .html>-<width>-<theme>.png).")
    if MEASURE_WORDS.search(focus) and not capture.get("measurements"):
        found.append("The requested measured values are missing (take them with evaluate steps and report "
                     "them in measurements).")
    return found


def _design_only(capture: dict) -> bool:
    shots = capture.get("screenshots") or []
    return bool(shots) and all(str(shot.get("file") or "").startswith("design-") for shot in shots)


def _summary(capture: dict) -> str:
    from orchestrator.workflows.ux_evidence import capture_summary
    if capture["status"] == "skipped":
        return "Screenshots skipped: " + capture["reason"]
    if capture["status"] == "playwright_missing":
        return "Screenshots blocked: Playwright is not installed. " + capture["reason"]
    return capture_summary({"ux_capture": capture})


async def _capture_turn(ctx, step_id: str, name: str, role: str, root: str | None, files: list[str] | None,
                        focus: str, module: Path) -> dict:
    """One QA capture turn in a throwaway checkout of the task commit, with the shared Playwright."""
    from orchestrator.workflows.ux_evidence import UXCaptureStep, _free_port
    url = await instance_url(ctx, root)
    main, servers = (None, []) if url else await main_servers(root)
    if servers:
        listed = "\n".join(f"- {s['url']} ({s['command']}, started in {s['folder']}/)" for s in servers)
        start = LIVE_BACKEND.format(main=main, servers=listed, capture_port=_free_port())
    else:
        start = START_APP.format(capture_port=_free_port())
    return await UXCaptureStep(step_id, name=name, message=GRAPH_CAPTURE_MESSAGE, limit=CAPTURE_LIMIT, role=role).capture(
        ctx, capture_files="\n".join(f"- {item}" for item in files) if files else "(unknown)",
        capture_focus=focus, capture_target=(RUNNING_INSTANCE.format(url=url) if url else "") + start,
        capture_limit=CAPTURE_LIMIT, capture_playwright=SHARED_PLAYWRIGHT.format(module=str(module)),
        browser_module=module, read_only=bool(servers))


async def run_capture_node(step, ctx, results: dict[str, Any]) -> StepResult:
    from orchestrator.workflows.graph import render_template
    from orchestrator.workflows import playwright_tools
    from orchestrator.workflows.ux_evidence import data_dir
    v = ctx.variables
    root = v.get("task_worktree") or v.get("cwd")
    missing = dict(v.get("_capture_missing") or {})
    request = (v.get("_recapture") or {}).get(step.step_id)
    files = await changed_ui_files(root, v.get("task_baseline"))
    if files == []:
        capture = {"status": "skipped", "reason": "the change touches no UI files.", "screenshots": [], "accessibility": []}
    # QA works in a fresh detached checkout without node_modules, so the task worktree's
    # own Playwright never loads there. Always prepare the shared copy.
    elif (shared := await playwright_tools.prepare(data_dir(ctx)))[0] is None:
        # The orchestrator could not install its own copy; QA is not asked to work around it.
        if step.step_id in missing:
            capture = {"status": "unavailable", "reason": "Playwright is still not installed. " + shared[1],
                       "screenshots": [], "accessibility": []}
        else:
            capture = {"status": "playwright_missing", "reason": shared[1], "screenshots": [], "accessibility": []}
    else:
        module = playwright_tools.module_path(data_dir(ctx))
        focus = render_template(step.node.get("instructions") or DEFAULT_FOCUS, v, results)
        known = (v.get("capture_check") or {}).get("data")
        if known:
            focus += "\n\nThe capture check before this task found this data in the app:\n" + str(known)
        if request:
            focus += ("\n\nThe reviewer rejected the previous screenshots and asked for this capture again:\n"
                      + request["reason"])
        attempt_focus, best = focus, None
        # One automatic retry when the result visibly misses what was asked for.
        for attempt in range(2):
            capture = await _capture_turn(ctx, step.step_id, step.name, step.role or CAPTURE_PROFILE, root,
                                          files, attempt_focus, module)
            if best and capture["status"] != "captured":
                # A failed retry never replaces screenshots the first attempt did take.
                capture = best
                break
            found = problems(capture, focus)
            if capture["status"] == "unavailable" and capture.get("reason"):
                # The app may have started and only the steps failed; one corrected try is cheap.
                found = ["The previous attempt returned no usable result: " + str(capture["reason"])]
            if not found or capture["status"] == "playwright_missing":
                break
            capture["problems"] = found
            if capture["status"] == "captured":
                best = capture
            attempt_focus = (focus + "\n\nA previous attempt at this capture was incomplete. Fix these:\n"
                             + "\n".join(f"- {item}" for item in found))
        if capture["status"] not in {"captured", "playwright_missing"}:
            capture["status"] = "unavailable"
        elif capture["status"] == "captured" and _design_only(capture):
            # Design references alone give the reviewer nothing to compare against.
            capture = {**capture, "status": "unavailable",
                       "reason": "Only design references were captured, no app screenshots. " + str(capture.get("reason") or "")}
    status = "blocked" if capture["status"] == "playwright_missing" else "done"
    if status == "blocked":
        missing[step.step_id] = capture["reason"]
    summary = _summary(capture)
    results[step.step_id] = {"status": status, "summary": summary, "outputs": {"screenshots": summary},
                             "findings": [], "artifacts": {"capture": capture}, "questions": [],
                             "next": None, "legacy": False}
    visits = dict(v.get("_graph_visits") or {})
    visits[step.step_id] = visits.get(step.step_id, 0) + 1
    pending = {k: r for k, r in (v.get("_recapture") or {}).items() if k != step.step_id}
    output = {"_graph": results, "_graph_visits": visits, "_capture_missing": missing, "_recapture": pending,
              f"{step.step_id}_summary": summary}
    if request:
        output["_budget_exempt"] = True  # bounded by RECAPTURE_LIMIT, not by the step budget
    # A missing Playwright is reported, not fatal: the run continues and reviewers judge from source.
    return StepResult(True, output=output, next_step=step.table.get(status) or step.table.get("done") or "__end__")


CHECK_STEP = "capture-check"
CHECK_FILE = "capture-check.json"
CHECK_DAYS = 7
CHECK_FOCUS = (
    'This is a short check, before the task starts, that screenshots work in this repository. Start the '
    'app as described below and capture one screenshot of its start page, 1280px wide, light theme. In '
    'reason, list the data the app shows in this mode with the URL to open each (for example song, record '
    'or account names), so later captures in this task can name data that exists. Nothing in the app '
    'changed yet; do not judge the design.'
)


def _check_key(root: str | None) -> str:
    """Repository and backend code version: a check that passed for both is reused."""
    from orchestrator.preflight import code_fingerprint
    common = Path(root or ".").resolve()
    code = code_fingerprint() or {}
    return f"{common}|{code.get('head', '')}|{code.get('edits', '')}"


def _check_cache(folder: Path) -> dict:
    try:
        return json.loads((folder / CHECK_FILE).read_text())
    except (OSError, ValueError):
        return {}


class CaptureCheckStep(Step):
    """Prove that capture works in this repository before any agent spends time on the task.

    Runs one short capture turn in the real agent sandbox, the way the task's capture node will.
    A pass is remembered per repository and backend code version for CHECK_DAYS days. A failure
    stops the run at once with the reason, instead of after implementation and review."""

    def __init__(self, role: str = CAPTURE_PROFILE):
        super().__init__(CHECK_STEP, name="Check screenshot capture")
        self.role = role

    async def execute(self, ctx) -> StepResult:
        from orchestrator.workflows import playwright_tools
        from orchestrator.workflows.merge_request import _run
        from orchestrator.workflows.ux_evidence import data_dir
        root = ctx.variables.get("task_worktree") or ctx.variables.get("cwd")
        try:
            main = (await _run(root, "git", "rev-parse", "--path-format=absolute", "--git-common-dir")).strip()
        except (OSError, RuntimeError, TypeError):
            main = root
        key = _check_key(str(Path(main).parent) if main and main.endswith(".git") else main)
        folder = data_dir(ctx) / "tools"
        cache = _check_cache(folder)
        saved = cache.get(key) or {}
        if saved.get("at", 0) > time.time() - CHECK_DAYS * 86400:
            return StepResult(True, output={"capture_check": saved})
        module, why = await playwright_tools.prepare(data_dir(ctx))
        if module is None:
            return self._stop("The orchestrator could not prepare Playwright: " + why)
        capture = await _capture_turn(ctx, self.step_id, self.name, self.role, root, None, CHECK_FOCUS, module)
        if capture["status"] != "captured" or _design_only(capture):
            return self._stop(str(capture.get("reason") or "The check took no screenshot."))
        saved = {"at": time.time(), "url": capture.get("url"), "data": str(capture.get("reason") or "")[:2000],
                 "screenshot": (capture.get("screenshots") or [{}])[0].get("path")}
        cache = {k: v for k, v in cache.items() if v.get("at", 0) > time.time() - CHECK_DAYS * 86400}
        cache[key] = saved
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / CHECK_FILE).write_text(json.dumps(cache, indent=1))
        except OSError:
            pass
        return StepResult(True, output={"capture_check": saved})

    def _stop(self, reason: str) -> StepResult:
        return StepResult(False, output={"_setup_stop": True, "capture_check": {"error": reason}}, error=(
            "Screenshot capture does not work in this repository, so the task stopped before any agent "
            "work. " + reason + " Fix the cause (for example a mock or demo mode the app can start "
            "in, or the dev server command), then Continue to check again."))


def _captures(upstream: list[str], results: dict[str, Any]):
    for nid in upstream:
        capture = ((results.get(nid) or {}).get("artifacts") or {}).get("capture")
        if isinstance(capture, dict):
            yield nid, capture


def capture_attachments(upstream: list[str], results: dict[str, Any]) -> list[dict]:
    """Screenshots from upstream capture nodes, as native image inputs for an agent turn."""
    return [{"attachment_id": f"capture-{nid}-{shot['file']}", "filename": shot["file"],
             "media_type": shot["media_type"], "byte_count": shot["bytes"], "path": shot["path"],
             "width": shot["width"], "step_evidence": True}
            for nid, capture in _captures(upstream, results) if capture.get("status") == "captured"
            for shot in capture.get("screenshots") or [] if Path(shot["path"]).is_file()]


def screenshot_options(upstream: list[str], results: dict[str, Any], run_id: str) -> list[dict]:
    """The screenshots option human nodes attach to their input request for the gallery."""
    options = []
    for nid, capture in _captures(upstream, results):
        if capture.get("status") == "skipped":
            continue
        folder = Path(capture.get("directory") or "").name
        options.append({
            "type": "screenshots", "node": nid, "status": capture.get("status"), "reason": capture.get("reason") or "",
            "commit": capture.get("commit"), "url": capture.get("url"),
            "items": [{"file": shot["file"], "path": f"{run_id}/{folder}/{shot['file']}", "screen": shot.get("screen"),
                       "state": shot.get("state"), "viewport": shot.get("viewport"), "theme": shot.get("theme"),
                       "width": shot.get("width")} for shot in capture.get("screenshots") or []],
        })
    return options


# Where each seeded graph captures: between these two nodes.
CAPTURE_POINTS = {"feedback": ("implement", "review"), "feature": ("checks", "ux-review"),
                  "feature-designed": ("checks", "ux-review"), "feature-lite": ("advisory-review", "acceptance")}


def insert_capture(data: dict[str, Any], after: str, before: str, node_id: str = "capture") -> bool:
    """Route ``after`` through a new capture node to ``before``. Returns whether it changed.

    A handoff edge after -> before is retargeted. A review edge (before reviews
    after) is kept for requested changes, and a handoff on done goes to the capture."""
    nodes = {node.get("id"): node for node in data.get("nodes", [])}
    if node_id in nodes or any(n.get("kind") == "capture" for n in nodes.values()):
        return False
    if after not in nodes or before not in nodes:
        return False
    edges = data.setdefault("edges", [])
    handoff = next((e for e in edges if e.get("from") == after and e.get("to") == before
                    and e.get("relation", "handoff") == "handoff"), None)
    review = next((e for e in edges if e.get("from") == after and e.get("to") == before
                   and e.get("relation") == "review"), None)
    if handoff:
        handoff["to"] = node_id
    elif review:
        edges.append({"id": f"{after}-{node_id}", "from": after, "to": node_id, "relation": "handoff",
                      "condition": "done", "note": "Screenshots are taken before review"})
    else:
        return False
    edges.append({"id": f"{node_id}-{before}", "from": node_id, "to": before, "relation": "handoff",
                  "condition": "*", "note": "Screenshots go to the next step; a missing Playwright is reported, not fatal"})
    position = nodes[before].get("position") or {}
    data["nodes"].insert(list(nodes).index(before), {
        "id": node_id, "label": "Screenshots", "kind": "capture", "profile": CAPTURE_PROFILE,
        "instructions": DEFAULT_FOCUS, "allowed_statuses": [], "outputs": [],
        "position": {"x": float(position.get("x", 0)) - 150.0, "y": float(position.get("y", 0)) + 180.0},
    })
    target = nodes[before]
    if target.get("kind") == "agent" and SCREENSHOT_REVIEW not in (target.get("instructions") or ""):
        target["instructions"] = (target.get("instructions") or "") + SCREENSHOT_REVIEW
    if isinstance(data.get("max_iterations"), int):
        # Each loop through the capture costs one more step.
        data["max_iterations"] = min(500, data["max_iterations"] + 6)
    return True


def adopt(name: str, data: dict[str, Any]) -> bool:
    point = CAPTURE_POINTS.get(name)
    return bool(point) and insert_capture(data, *point)


def add_visual_review(data: dict[str, Any]) -> None:
    """Tell each agent node a capture node hands off to how to judge the screenshots."""
    nodes = {node.get("id"): node for node in data.get("nodes", []) if isinstance(node, dict)}
    for capture in [n for n in nodes.values() if n.get("kind") == "capture"]:
        for edge in data.get("edges", []):
            target = nodes.get(edge.get("to")) if edge.get("from") == capture.get("id") else None
            if target and (target.get("kind") or "agent") == "agent" \
                    and DESIGN_COMPARE not in (target.get("instructions") or ""):
                target["instructions"] = (target.get("instructions") or "") + VISUAL_REVIEW


# ── Removing visual QA (December 2026) ──────────────────────────────────
# The developer checks screens by hand, so the seeded graphs no longer take
# screenshots or run the advisory visual UX review. The capture node kind stays
# runnable for tasks that started with it.

VISUAL_REVIEW_NODES = {"feature": "ux-review", "feature-designed": "ux-review"}
VISUAL_QA_GRAPHS = ("feature", "feature-designed", "feature-lite", "feedback")


def _drop_node(data: dict[str, Any], node_id: str) -> None:
    """Remove a pass-through node, joining its inputs to its successors.

    An input edge into the node is retargeted to each successor, unless the
    source already reaches that successor (for example through a review edge),
    in which case the edge is dropped."""
    edges = data.get("edges", [])
    incoming = [e for e in edges if e.get("to") == node_id]
    outgoing = [e for e in edges if e.get("from") == node_id]
    successors = [e.get("to") for e in outgoing if e.get("to") != node_id]
    kept = [e for e in edges if e.get("to") != node_id and e.get("from") != node_id]
    for edge in incoming:
        source = edge.get("from")
        for target in successors:
            if source == target or any(e.get("from") == source and e.get("to") == target for e in kept):
                continue
            kept.append({**edge, "id": f"{source}-{target}", "to": target})
    data["edges"] = kept
    data["nodes"] = [n for n in data.get("nodes", []) if n.get("id") != node_id]
    if data.get("entry") == node_id and successors:
        data["entry"] = successors[0]


def remove_visual_qa(name: str, data: dict[str, Any]) -> bool:
    """Drop screenshot capture and visual UX review nodes from a graph. Returns whether it changed."""
    changed = False
    for node in [n for n in data.get("nodes", []) if n.get("kind") == "capture"]:
        _drop_node(data, node["id"])
        changed = True
    review = VISUAL_REVIEW_NODES.get(name)
    if review and any(n.get("id") == review for n in data.get("nodes", [])):
        _drop_node(data, review)
        changed = True
    if not changed:
        return False
    gone = "{{" + (review or "capture") + "."
    for node in data.get("nodes", []):
        text = node.get("instructions") or ""
        text = text.replace(SCREENSHOT_REVIEW, "")
        text = "\n".join(line for line in text.split("\n") if gone not in line)
        node["instructions"] = text
    return True
