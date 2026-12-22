"""Visual UX evidence for the advisory final report.

QA captures screenshots and an accessibility scan from a disposable detached
worktree, so the task checkout never gains untracked files. That copy has no
ignored files, so the installed dependencies of the task worktree (every
``node_modules`` near its root) are cloned into it first, and QA can start the
app without installing anything. The UX designer
receives the images as native image inputs. Capture is best effort: when the
app cannot run, the report proceeds from source and says so.
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from orchestrator.workflows.steps import ReviewStep, Step, StepResult

MAX_SCREENSHOTS = 8
DEPENDENCY_DIRS = ('node_modules',)
DEPENDENCY_DEPTH = 2
COPY_SECONDS = 300
# Screenshots live under <data_dir>/ux-evidence/<run_id>/<capture id>/.
EVIDENCE_DIR = 'ux-evidence'


def data_dir(ctx) -> Path:
    from orchestrator.config import DEFAULT_DATA_DIR
    orch = getattr(getattr(ctx.registry, 'task_service', None), 'orch', None)
    return orch.config.data_dir if orch else DEFAULT_DATA_DIR

def dependency_folders(root) -> list[Path]:
    """Installed dependency folders at the worktree root or up to two levels down, relative to it."""
    base = Path(root)
    found, level = [], [base]
    for _ in range(DEPENDENCY_DEPTH + 1):
        nxt = []
        for folder in level:
            try:
                children = [c for c in folder.iterdir() if c.is_dir() and not c.is_symlink()]
            except OSError:
                continue
            for child in children:
                if child.name in DEPENDENCY_DIRS:
                    found.append(child.relative_to(base))
                elif not child.name.startswith('.'):
                    nxt.append(child)
        level = nxt
    return found


def _clone(source: Path, target: Path) -> None:
    # Copy-on-write where the filesystem supports it, keeping symlinks such as node_modules/.bin.
    flags = ['-cR'] if sys.platform == 'darwin' else ['-a', '--reflink=auto']
    try:
        subprocess.run(['cp', *flags, str(source), str(target)], check=True, timeout=COPY_SECONDS,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except (OSError, subprocess.SubprocessError):
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(source, target, symlinks=True)


async def seed_dependencies(root, checkout: Path) -> list[str]:
    """Clone the task worktree's installed dependencies into the fresh capture checkout.

    A detached ``git worktree add`` has no ignored files, so without this QA must reinstall
    every package before the app can start. Returns the copied folders; failures are skipped
    and QA may still install them itself."""
    copied = []
    for rel in dependency_folders(root):
        target = checkout / rel
        if target.exists() or not target.parent.is_dir():
            continue
        try:
            await asyncio.to_thread(_clone, Path(root) / rel, target)
            copied.append(str(rel))
        except (OSError, shutil.Error):
            shutil.rmtree(target, ignore_errors=True)
    return copied


CAPTURE_MESSAGE = (
    'Capture visual UX evidence for an advisory UX report. You work in a disposable '
    'detached copy of the task commit: {capture_checkout}\n'
    'Request: {task_description}\nFiles changed: {implementation_files}\n'
    'UX acceptance criteria (focus screens and states on these):\n{ux_criteria}\n\n'
    '1. Find how to run the UI locally from repository instructions and command definitions '
    '(use make help when available). Install missing declared dependencies only with repository '
    'setup commands into ignored directories inside this copy.\n'
    '2. Start the app bound to 127.0.0.1, preferring port {capture_port}. Use isolated temporary '
    'data; never the developer\'s live services, data or configuration.\n'
    '3. Use an installed Playwright (repository dependency or global) to capture PNG screenshots of the '
    'affected screens at 1280x800 and 390x844. Include empty, loading or error states only when '
    'reachable without editing code. When axe-core is available, run it on the same pages.\n'
    '4. Save at most ' + str(MAX_SCREENSHOTS) + ' PNG files in {capture_dir}, named '
    '<screen>-<state>-<width>.png.\n'
    '5. Stop every process you started before you finish.\n'
    'Do not edit or commit tracked files, run tests, typecheck or lint, or push. Spend little effort on '
    'setup: if the app cannot start after one reasonable attempt, stop and report unavailable.\n'
    'Return ONLY JSON: status (captured or unavailable), reason, url, screenshots '
    '(array of {{file, screen, state, viewport}}), accessibility (array of {{rule, impact, target, '
    'summary}}, empty when not run), commands (array of commands run).'
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def _criteria(variables) -> str:
    """Stable criterion IDs and statements only; never the whole plan."""
    contract = variables.get('ux_contract') or {}
    rows = contract.get('criteria') or [] if isinstance(contract, dict) else []
    if rows:
        return '\n'.join(f"{r.get('id')}: {r.get('statement')}" for r in rows if r.get('applicable', True))
    text = str(variables.get('ux_assessment') or '')
    lines = [line.strip() for line in text.splitlines() if re.match(r'^\s*(?:[-*]\s*)?(?:UX-\d+|\d+\.)', line)]
    return '\n'.join(lines[:20]) or text[:4000]


def _report(text):
    from orchestrator.workflows.feedback import trailing_json
    try:
        value = trailing_json(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


class UXCaptureStep(Step):
    """Best-effort screenshots and accessibility scan for the final UX report."""

    role = 'qa'

    def __init__(self, step_id='ux-capture', name='Capture UX Evidence', next_step='ux-report',
                 message=CAPTURE_MESSAGE, limit=MAX_SCREENSHOTS, role=None, **kwargs):
        super().__init__(step_id, name=name, **kwargs)
        self.next_step = next_step
        self.message, self.limit = message, limit
        if role:
            self.role = role

    async def execute(self, ctx):
        capture = await self.capture(ctx)
        if capture['status'] != 'captured':
            capture = {**capture, 'status': 'unavailable'}
        return StepResult(True, output={'ux_capture': capture}, next_step=self.next_step)

    async def capture(self, ctx, browser_module=None, read_only=False, **fields):
        """Run the QA capture turn and return the ux_capture record.

        Status is captured, unavailable, or whatever other status the agent
        reported (such as playwright_missing). ``fields`` fill extra message placeholders.
        ``browser_module`` is the shared Playwright; with it, Chromium runs outside the agent
        sandbox during the turn and QA connects to it. ``read_only`` makes the runner block
        every non-GET request the page sends, for captures that use the developer's live backend."""
        from orchestrator.agents.base import AgentInput
        from orchestrator.attachments import AttachmentService
        from orchestrator.workflows.merge_request import _run

        def unavailable(reason, status='unavailable'):
            return {'status': status, 'reason': reason, 'screenshots': [], 'accessibility': []}

        root = ctx.variables.get('task_worktree') or ctx.variables.get('cwd')
        agent = ctx.get_agent_for_role(self.role)
        if not agent or not root:
            return unavailable('No QA agent or checkout is available for visual capture.')
        # Real path: on macOS /var is a symlink to /private/var, and QA stopped when the
        # checkout it saw differed from the paths in its instructions.
        scratch = Path(tempfile.mkdtemp(prefix='orch-ux-capture-')).resolve()
        checkout = scratch / 'checkout'
        shots = checkout / '.orch-ux-evidence'
        try:
            await _run(root, 'git', 'worktree', 'add', '--detach', str(checkout), 'HEAD')
            shots.mkdir()
            copied = await seed_dependencies(root, checkout)
            message = self.message.format(**{
                **ctx.variables, 'capture_checkout': checkout, 'capture_dir': shots,
                'capture_port': _free_port(), 'ux_criteria': _criteria(ctx.variables), **fields})
            message += ('\nInstalled dependencies were copied into this checkout from the task worktree: '
                        + ', '.join(copied) + '. Use them as they are.') if copied else ''
            # Capture must use the shell and local ports: the user's desktop MCP tools (a JS REPL
            # without require, computer use) are switched off and sandboxed network is allowed.
            from orchestrator.agents.codex import capture_thread_config
            from orchestrator.workflows import playwright_tools
            config = capture_thread_config() if agent.role.backend == 'codex' else None
            thread = await ctx.acquire_thread(agent, self.step_id, cwd=str(checkout), fresh=True,
                                              **({'thread_config': config} if config else {}))
            await ctx.persist_step_thread(agent, thread)
            async with playwright_tools.browser_server(browser_module) as (endpoint, why):
                if browser_module:
                    runner = playwright_tools.write_runner(scratch, browser_module)
                    spec = shots / 'shots.json'
                    command = (('CAPTURE_READ_ONLY=1 ' if read_only else '') + f'node {runner} {spec}'
                               + (f' {endpoint}' if endpoint else ''))
                    message += (
                        '\nHow to take the screenshots: do not write Playwright code and do not start the app '
                        'server yourself (a server started in one shell call is killed when that call returns). '
                        f'Write the JSON file {spec} shaped as {{"out_dir": "{shots}", '
                        '"server": {"cwd": "<folder to run in, relative to the checkout>", "command": "<the '
                        'repository\'s dev server command bound to 127.0.0.1 on the port you chose>", "url": '
                        '"http://127.0.0.1:<port>/"}, "shots": [{"file": "<screen>-<state>-<width>-<theme>.png", '
                        '"url": "http://127.0.0.1:<port>/... or file:///...", "width": 1280, "height": 900, '
                        '"theme": "light", "full_page": true, "selector": "<optional css: screenshot only this '
                        'element>", "expect": ["<css of an element this shot must show whole>"], "steps": '
                        '[{"click": "<css>"}, {"focus": "<css>"}, {"press": "n"}, {"fill": ["<css>", "text"]}, '
                        '{"wait_for": "<css>"}, {"wait_for_idle": true}, {"scroll_into_view": "<css>"}, '
                        '{"drag": ["<from css>", "<to css>"]}, {"wait": 500}, '
                        '{"evaluate": "<js expression run in the page>"}]}]}. Steps run in order before the '
                        'screenshot. Keys go to the focused element, so before a press that a component handles '
                        'itself, click or focus that component, and after each step that changes the screen, '
                        'wait_for an element of the new state. Use the lowercase key unless the shortcut needs '
                        'Shift. An evaluate step\'s return value (keep it JSON-serialisable) comes back in that '
                        'shot\'s "values", which is how you measure sizes, bounding boxes and selections. When the '
                        'page scrolls inside a container, full_page never shows what is below that container\'s '
                        'fold: give the shot a "selector" for the part to show (the runner scrolls to it and '
                        'screenshots just that element). List the main element of each state in "expect"; the '
                        'runner reports any that are cut off as "clipped", and a clipped shot does not count. '
                        'The runner waits for network requests to settle after loading; add wait_for_idle after '
                        'steps that load data. drag moves the mouse from one element to another with the button '
                        'held (give the same selector twice to drag across one element), for selection checks such '
                        'as an evaluate step returning window.getSelection().toString(). Leave out "server" when every shot is a '
                        'file:// design screen or a running test instance. Then run this exact command with '
                        f'your shell command tool and wait for it to exit, up to 4 minutes (with exec_command pass yield_time_ms 240000): {command}\n'
                        'The runner starts the server, waits up to 2 minutes for its url to answer, takes every '
                        'shot, stops the server and prints one result per shot, with the end of server.log when '
                        'something failed. When it fails, fix the server command, url or steps and run it again, '
                        'at most three times in total. Never run it in a JavaScript REPL or browser tool, and '
                        'never launch a browser yourself. These paths and the browser address were made for this '
                        'turn by the orchestrator; use them as given.'
                        + (' A Chromium browser already runs outside your sandbox for this command.' if endpoint
                           else f' The orchestrator could not start a browser ({why}), so the command launches one.')
                        + (' The command blocks every non-GET request from the page and lists them as blocked_writes; '
                           'keep that prefix.' if read_only else ''))
                result = await agent.send_message(thread, AgentInput(message, effort='medium'))
                report = _report(result.full_text) or {}
                if (browser_module and result.ok and report.get('status') not in {'captured', 'playwright_missing'}
                        and not any(shots.glob('*.png'))):
                    # QA sometimes ends its turn before running the runner; one nudge in the same thread.
                    result = await agent.send_message(thread, AgentInput(
                        'You returned without any screenshots, and the capture runner has not produced any. '
                        f'Write {spec} with every shot the assignment asks for, run this exact command now and '
                        f'wait for it to exit: {command}\nThen return the JSON report.', effort='medium'))
            report = _report(result.full_text) or {}
            if not result.ok or report.get('status') != 'captured':
                status = str(report.get('status') or 'unavailable') if result.ok else 'unavailable'
                return unavailable(report.get('reason') or result.error or 'Capture returned no report.', status)
            target = data_dir(ctx) / EVIDENCE_DIR / ctx.run_id / uuid.uuid4().hex[:8]
            target.mkdir(parents=True, mode=0o700)
            described = {Path(str(s.get('file', ''))).name: s for s in report.get('screenshots') or []
                         if isinstance(s, dict)}
            # The runner's own record of each shot: evaluate values and elements cut off by a scroll box.
            try:
                runner_rows = {str(r.get('file')): r for r in json.loads((shots / 'results.json').read_text())
                               if isinstance(r, dict)}
            except (OSError, ValueError, TypeError, AttributeError):
                runner_rows = {}
            evidence = []
            for path in sorted(shots.glob('*.png'))[:self.limit]:
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    media, width, _ = AttachmentService.validate_image(path)
                except ValueError:
                    continue
                if not width:
                    continue
                stored = target / path.name
                shutil.copyfile(path, stored)
                stored.chmod(0o600)
                info = described.get(path.name, {})
                evidence.append({'file': path.name, 'path': str(stored), 'media_type': media, 'width': width,
                                 'bytes': stored.stat().st_size, 'screen': info.get('screen'),
                                 'state': info.get('state'), 'viewport': info.get('viewport'),
                                 'theme': info.get('theme'),
                                 **({'clipped': [str(c) for c in runner_rows[path.name]['clipped']][:10]}
                                    if (runner_rows.get(path.name) or {}).get('clipped') else {})})
            if not evidence:
                return unavailable('Capture reported success but produced no valid PNG screenshots.')
            return {'status': 'captured', 'reason': report.get('reason', ''), 'url': report.get('url'),
                    'commit': await _run(root, 'git', 'rev-parse', 'HEAD'),
                    'directory': str(target), 'screenshots': evidence,
                    'accessibility': [a for a in report.get('accessibility') or [] if isinstance(a, dict)][:30],
                    'measurements': ([m for m in report.get('measurements') or [] if isinstance(m, dict)]
                                     or measured(runner_rows))[:60]}
        except (OSError, RuntimeError, ValueError) as exc:
            return unavailable(f'Visual capture failed: {exc}')
        finally:
            try:
                await _run(root, 'git', 'worktree', 'remove', '--force', str(checkout))
            except (OSError, RuntimeError):
                pass
            shutil.rmtree(scratch, ignore_errors=True)


def measured(rows: dict) -> list[dict]:
    """Evaluate values from the runner's results.json, for when the agent's report has none."""
    return [{'name': f'{name} evaluate {index}', 'value': value}
            for name, row in rows.items() for index, value in enumerate(row.get('values') or [], 1)]


def capture_summary(variables) -> str:
    capture = variables.get('ux_capture') or {}
    if capture.get('status') != 'captured':
        reason = capture.get('reason') or 'Visual capture did not run.'
        return ('Visual evidence: unavailable (' + reason + '). Judge from source and list visual, '
                'responsive and keyboard checks as outstanding validation.')
    lines = ['Visual evidence: screenshots of commit ' + str(capture.get('commit', ''))[:12] +
             ' are attached as images:']
    for shot in capture['screenshots']:
        theme = f", {shot['theme']} theme" if shot.get('theme') else ''
        lines.append(f"- {shot['file']}: {shot.get('screen') or 'screen'}, {shot.get('state') or 'default'}, "
                     f"{shot.get('viewport') or str(shot['width']) + 'px'}{theme}")
    if capture.get('measurements'):
        lines.append('Measured in the app:')
        lines += [f"- {m.get('name', '?')}: {str(m.get('value', ''))[:300]}" for m in capture['measurements']]
    if capture.get('problems'):
        lines.append('Capture problems (what these screenshots do not show):')
        lines += [f'- {p}' for p in capture['problems']]
    if capture.get('accessibility'):
        lines.append('Automated accessibility scan (axe):')
        lines += [f"- {a.get('impact', '?')} {a.get('rule', '')}: {a.get('target', '')} {a.get('summary', '')}"
                  for a in capture['accessibility']]
    else:
        lines.append('No automated accessibility scan ran.')
    lines.append('Screenshots show rendered output only; interaction, focus order and screen-reader '
                 'behaviour still need manual validation.')
    return '\n'.join(lines)


REPORT_FORMAT = (
    'Final report format:\n'
    '1. One line per criterion: UX-n: <met, unmet or not verifiable>. <evidence>\n'
    '2. Unmet criteria and other material findings, highest impact first, each with location, '
    'user impact and proposed fix.\n'
    '3. Outstanding validation.\n'
    '4. A fenced block tagged ux_followups containing a JSON array of {"priority": "P1|P2|P3", '
    '"criterion": "UX-n", "location": "file:line", "issue": "...", "fix": "..."} for every '
    'unresolved item (empty array when none).\n'
    'Do not end with approval or rejection markers.'
)

FOLLOWUPS = re.compile(r'^```ux_followups[ \t]*\n(.*?)\n```[ \t]*$', re.M | re.S)


def parse_followups(text: str) -> list[dict]:
    """Read the report's structured follow-up list; malformed blocks are ignored."""
    match = FOLLOWUPS.search(text or '')
    if not match:
        return []
    try:
        rows = json.loads(match.group(1))
    except ValueError:
        return []
    keep = ('priority', 'criterion', 'location', 'issue', 'fix')
    return [{k: str(r[k]) for k in keep if r.get(k)} for r in rows
            if isinstance(r, dict) and r.get('issue')][:20] if isinstance(rows, list) else []


class UXReportStep(ReviewStep):
    """Advisory final report that sees captured screenshots and records follow-ups."""

    def __init__(self, **kwargs):
        kwargs.setdefault('advisory', True)
        kwargs.setdefault('fresh_thread', True)
        super().__init__(**kwargs)

    def evidence(self, ctx):
        capture = ctx.variables.get('ux_capture') or {}
        if capture.get('status') != 'captured':
            return []
        return [{'attachment_id': 'ux-capture-' + s['file'], 'filename': s['file'], 'media_type': s['media_type'],
                 'byte_count': s['bytes'], 'path': s['path'], 'width': s['width'], 'step_evidence': True}
                for s in capture['screenshots'] if Path(s['path']).is_file()]

    async def _execute(self, ctx):
        ctx.variables['ux_capture_summary'] = capture_summary(ctx.variables)
        ctx.variables['ux_criteria'] = _criteria(ctx.variables)
        result = await super()._execute(ctx)
        if result.success:
            text = result.output.get(f'{self.output_namespace}_text', '')
            result.output['ux_followups'] = parse_followups(text)
            result.output['ux_capture_summary'] = ctx.variables['ux_capture_summary']
        return result
