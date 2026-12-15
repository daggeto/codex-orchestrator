"""Visual UX evidence for the advisory final report.

QA captures screenshots and an accessibility scan from a disposable detached
worktree, so the task checkout never gains untracked files. The UX designer
receives the images as native image inputs. Capture is best effort: when the
app cannot run, the report proceeds from source and says so.
"""
from __future__ import annotations

import json
import re
import shutil
import socket
import tempfile
import uuid
from pathlib import Path

from orchestrator.workflows.steps import ReviewStep, Step, StepResult

MAX_SCREENSHOTS = 8
# Screenshots live under <data_dir>/ux-evidence/<run_id>/<capture id>/.
EVIDENCE_DIR = 'ux-evidence'


def data_dir(ctx) -> Path:
    from orchestrator.config import DEFAULT_DATA_DIR
    orch = getattr(getattr(ctx.registry, 'task_service', None), 'orch', None)
    return orch.config.data_dir if orch else DEFAULT_DATA_DIR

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

    async def capture(self, ctx, **fields):
        """Run the QA capture turn and return the ux_capture record.

        Status is captured, unavailable, or whatever other status the agent
        reported (such as playwright_missing). ``fields`` fill extra message placeholders."""
        from orchestrator.agents.base import AgentInput
        from orchestrator.attachments import AttachmentService
        from orchestrator.workflows.merge_request import _run

        def unavailable(reason, status='unavailable'):
            return {'status': status, 'reason': reason, 'screenshots': [], 'accessibility': []}

        root = ctx.variables.get('task_worktree') or ctx.variables.get('cwd')
        agent = ctx.get_agent_for_role(self.role)
        if not agent or not root:
            return unavailable('No QA agent or checkout is available for visual capture.')
        scratch = Path(tempfile.mkdtemp(prefix='orch-ux-capture-'))
        checkout = scratch / 'checkout'
        shots = checkout / '.orch-ux-evidence'
        try:
            await _run(root, 'git', 'worktree', 'add', '--detach', str(checkout), 'HEAD')
            shots.mkdir()
            message = self.message.format(**{
                **ctx.variables, 'capture_checkout': checkout, 'capture_dir': shots,
                'capture_port': _free_port(), 'ux_criteria': _criteria(ctx.variables), **fields})
            thread = await ctx.acquire_thread(agent, self.step_id, cwd=str(checkout), fresh=True)
            await ctx.persist_step_thread(agent, thread)
            result = await agent.send_message(thread, AgentInput(message, effort='medium'))
            report = _report(result.full_text) or {}
            if not result.ok or report.get('status') != 'captured':
                status = str(report.get('status') or 'unavailable') if result.ok else 'unavailable'
                return unavailable(report.get('reason') or result.error or 'Capture returned no report.', status)
            target = data_dir(ctx) / EVIDENCE_DIR / ctx.run_id / uuid.uuid4().hex[:8]
            target.mkdir(parents=True, mode=0o700)
            described = {Path(str(s.get('file', ''))).name: s for s in report.get('screenshots') or []
                         if isinstance(s, dict)}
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
                                 'theme': info.get('theme')})
            if not evidence:
                return unavailable('Capture reported success but produced no valid PNG screenshots.')
            return {'status': 'captured', 'reason': report.get('reason', ''), 'url': report.get('url'),
                    'commit': await _run(root, 'git', 'rev-parse', 'HEAD'),
                    'directory': str(target), 'screenshots': evidence,
                    'accessibility': [a for a in report.get('accessibility') or [] if isinstance(a, dict)][:30]}
        except (OSError, RuntimeError, ValueError) as exc:
            return unavailable(f'Visual capture failed: {exc}')
        finally:
            try:
                await _run(root, 'git', 'worktree', 'remove', '--force', str(checkout))
            except (OSError, RuntimeError):
                pass
            shutil.rmtree(scratch, ignore_errors=True)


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
