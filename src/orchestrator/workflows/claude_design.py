"""The Claude Design graph node: run ``/design`` in an embedded terminal and wait.

A ``design`` node starts an interactive Claude Code session in the checkout that
holds the prepared design folder, as an orchestrator terminal session the user
can open as a tab, watch and type into. The node reads the session's output for
progress and finishes when the folder contract is complete:

- ``design.json`` passes ``design_files.read_manifest`` and ``canvas-url.txt`` exists,
- both were written after this visit started, and
- the session has gone quiet (no output and no file changes for ``QUIET_SECONDS``).

When the design approval node requests changes, the node runs again: the
feedback is pasted into the same live Claude session, or a new
``claude --continue`` run starts when Claude has exited, and the node waits for
completion again. With ``claude_design_launch=desktop`` nothing is launched: the
user opens the Claude Desktop link and the node only watches the folder.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from pathlib import Path

from orchestrator.claude_design import (
    checkout_of, claude_command, design_ready, desktop_url, feedback_prompt, folder_updated,
    launch_prompt, normalize_design_brief, parse_output, read_decisions, relative_folder, shell_script)
from orchestrator.design_files import DESIGN_FILE_VARIABLE
from orchestrator.workflows.steps import StepResult

logger = logging.getLogger(__name__)

STATE_KEY = '_claude_design'
POLL_SECONDS = 3.0
QUIET_SECONDS = 20.0
EXIT_GRACE_SECONDS = 60.0
DEFAULT_TIMEOUT_MINUTES = 60
OUTPUT_LINES = 400
PASTE_START, PASTE_END = b'\x1b[200~', b'\x1b[201~'


def _timeout_minutes(variables) -> float:
    try:
        value = float(variables.get('claude_design_timeout_minutes') or DEFAULT_TIMEOUT_MINUTES)
    except (TypeError, ValueError):
        value = DEFAULT_TIMEOUT_MINUTES
    return max(1.0, min(value, 24 * 60))


def _feedback(step, results) -> str | None:
    """The latest requested changes from a node that routes back to this one."""
    for nid in step.upstream:
        result = results.get(nid) or {}
        if result.get('status') == 'changes_requested' and str(result.get('summary') or '').strip():
            return str(result['summary'])
    return None


async def _workspace_id(ctx, checkout: Path) -> str | None:
    """The workspace whose checkout holds the design folder, so the terminal tab opens there."""
    row = await ctx.store.one("SELECT workspace_id FROM workspaces WHERE path=? AND status='active'", (str(checkout),))
    if row:
        return row['workspace_id']
    task = await ctx.store.task(ctx.variables.get('task_id')) if ctx.variables.get('task_id') else None
    return task['workspace_id'] if task else None


class DesignRun:
    """One visit of a design node."""

    def __init__(self, step, ctx, results):
        self.step, self.ctx, self.results = step, ctx, results
        service = getattr(ctx.registry, 'task_service', None)
        self.terminals = getattr(getattr(service, 'orch', None), 'terminals', None)
        self.state: dict = dict(ctx.variables.get(STATE_KEY) or {})
        self.visit = (ctx.variables.get('_graph_visits') or {}).get(step.step_id, 0)
        self._saved: dict = {}
        self._saved_at = 0.0
        self._phase: str | None = None
        self.source = 'buffer'

    # ── State ───────────────────────────────────────────────────────────
    async def save(self, phase: str | None = None):
        """Persist the state when it changed. Activity-only changes are throttled."""
        now = time.time()
        visible = {k: v for k, v in self.state.items() if k != 'updated_at'}
        if visible == self._saved:
            return
        noisy = ('activity', 'artifact_calls')
        only_noise = {k: v for k, v in visible.items() if k not in noisy} == {k: v for k, v in self._saved.items() if k not in noisy}
        if only_noise and now - self._saved_at < 15:
            return
        self._saved, self._saved_at = dict(visible), now
        self.state['updated_at'] = now
        self.ctx.variables[STATE_KEY] = self.state
        try:
            await self.ctx.persist()
        except ValueError as exc:  # A newer run owns the checkpoint; keep running.
            logger.warning('Claude Design state was not saved: %s', exc)
        if phase and phase != self._phase and self.ctx.variables.get('task_id'):
            self._phase = phase
            await self.ctx.store.task_status(self.ctx.variables['task_id'], 'active', phase, expected=('active',))

    def fail(self, message: str) -> StepResult:
        self.state.update(status='failed', message=message)
        return StepResult(False, output={STATE_KEY: self.state}, error=message)

    # ── Terminal ────────────────────────────────────────────────────────
    async def _attach(self, command: str | None = None):
        return await self.terminals.attach(self.state['session_id'], self.state['workspace_id'],
                                           self.state['checkout'], 'Claude Design', command=command)

    async def _launch(self, prompt: str, *, continue_session: bool):
        """Start a Claude run: in a new terminal session, or typed into the live shell."""
        self.state['runs'] = self.state.get('runs', 0) + 1
        script = shell_script(claude_command(prompt, continue_session=continue_session), self.state['runs'])
        if await self.terminals.is_live(self.state['session_id']):
            session, _ = await self._attach()
            self.terminals.write(session, script.encode() + b'\r')
        else:
            await self._attach(script)
        self.state['launched_at'] = time.time()

    async def _output(self) -> str:
        """Recent output. tmux gives the rendered screen; the line buffer is only a rough log."""
        try:
            result = await self.terminals.output(self.state['session_id'], OUTPUT_LINES)
        except (LookupError, ValueError):
            return ''
        self.source = result.get('source', 'buffer')
        return result['text']

    async def _claude_running(self) -> bool:
        if not await self.terminals.is_live(self.state['session_id']):
            return False
        return self.state.get('runs', 0) not in parse_output(await self._output()).exits

    async def _send(self, text: str):
        """Paste text into the running Claude prompt and submit it."""
        session, _ = await self._attach()
        self.terminals.write(session, PASTE_START + text.encode() + PASTE_END)
        await asyncio.sleep(0.3)
        self.terminals.write(session, b'\r')
        self.state['launched_at'] = time.time()

    # ── Visit ───────────────────────────────────────────────────────────
    async def start(self, folder: str, prompt: str) -> str | None:
        """Launch or continue the session for this visit. Returns an error, or None."""
        checkout = checkout_of(folder)
        mode = str(self.ctx.variables.get('claude_design_launch') or 'terminal').lower()
        resumed = self.state.get('visit') == self.visit and self.state.get('started_at')
        feedback = _feedback(self.step, self.results) if self.visit else None
        if not resumed:
            self.state.update(
                visit=self.visit, started_at=time.time(), launched_at=time.time(), folder=folder,
                checkout=str(checkout), relative=relative_folder(folder), prompt=prompt,
                desktop_url=desktop_url(feedback_prompt(feedback) if feedback else prompt, checkout),
                feedback=feedback, status='starting', message=None, prompt_waiting=None,
                deadline=time.time() + _timeout_minutes(self.ctx.variables) * 60)
            self.state.setdefault('session_id', uuid.uuid4().hex)
            self.state.setdefault('runs', 0)
            self.state['workspace_id'] = self.state.get('workspace_id') or await _workspace_id(self.ctx, checkout)
        if mode == 'desktop' or self.terminals is None or not self.state.get('workspace_id'):
            reason = ('Waiting for Claude Desktop. Open it with the link, then this step finishes when the folder is written.'
                      if mode == 'desktop' else 'No terminal is available here. Open Claude Desktop with the link instead.')
            self.state.update(mode='desktop', status='waiting_desktop', message=reason)
            await self.save('Claude Design: waiting for Claude Desktop')
            return None
        self.state['mode'] = 'terminal'
        try:
            if resumed:
                if not await self._claude_running():
                    # A run that never started gets the original prompt; otherwise continue the conversation.
                    earlier = self.state.get('runs', 0) > 0
                    await self._launch('Continue following ' + self.state['relative'] + '/INSTRUCTIONS.md.' if earlier else prompt,
                                       continue_session=earlier)
            elif feedback:
                text = feedback_prompt(feedback)
                if await self._claude_running():
                    await self._send(text)
                else:
                    await self._launch(text, continue_session=True)
            else:
                await self._launch(prompt, continue_session=False)
        except (OSError, ValueError, RuntimeError) as exc:
            self.state.update(mode='desktop', status='waiting_desktop',
                              message=f'The terminal launch failed ({exc}). Open Claude Desktop with the link instead.')
            await self.save('Claude Design: waiting for Claude Desktop')
            return None
        self.state.update(status='designing', message='Claude Design is working in the terminal tab.')
        await self.save('Claude Design is working')
        return None

    async def watch(self, folder: str) -> StepResult:
        path = Path(folder)
        terminal = self.state.get('mode') == 'terminal'
        exited_at = None
        while True:
            await asyncio.sleep(POLL_SECONDS)
            now = time.time()
            manifest, missing = design_ready(path)
            updated = folder_updated(path)
            fresh = updated > self.state['launched_at']
            last_output = updated
            if terminal:
                progress = parse_output(await self._output())
                session = self.terminals.sessions.get(self.state['session_id'])
                if session and session.last_output_at:
                    last_output = max(last_output, session.last_output_at)
                if progress.canvas_url:
                    self.state['canvas_url'] = progress.canvas_url
                self.state['activity'] = progress.last_line or self.state.get('activity')
                self.state['artifact_calls'] = max(progress.artifact_calls, self.state.get('artifact_calls', 0))
                self.state['prompt_waiting'] = progress.prompt
                exited = self.state.get('runs', 0) in progress.exits or not await self.terminals.is_live(self.state['session_id'])
                if progress.prompt:
                    self.state.update(status='needs_you', message=progress.prompt)
                    await self.save('Claude Design needs you in the terminal')
                elif exited:
                    exited_at = exited_at or now
                    self.state.update(status='exited', message='Claude exited. Waiting for the design folder.')
                    await self.save('Claude Design exited')
                else:
                    exited_at = None
                    self.state.update(status='designing' if progress.working else 'idle',
                                      message=missing if not manifest else 'Design folder written; waiting for the session to settle.')
                    await self.save('Claude Design is working' if progress.working else 'Claude Design is idle')
                # Without tmux the buffer keeps stale redraws, so only the quiet period counts there.
                busy = (progress.working and self.source == 'tmux') or bool(progress.prompt)
            else:
                busy = False
                self.state['message'] = (self.state.get('message') if not manifest else 'Design folder written; waiting for it to settle.')
                await self.save()
            if manifest and fresh and not busy and now - last_output >= QUIET_SECONDS:
                return await self.complete(path, manifest)
            if terminal and exited_at and now - exited_at >= EXIT_GRACE_SECONDS:
                return self.fail('Claude exited before the design folder was complete'
                                 + (f' ({missing}).' if missing else '.') + ' Continue the task to start it again.')
            if now > self.state['deadline']:
                minutes = round(_timeout_minutes(self.ctx.variables))
                self.state['status'] = 'timed_out'
                return self.fail(f'Claude Design did not finish the design folder within {minutes} minutes'
                                 + (f' ({missing}).' if missing else '.') + ' Continue the task to keep waiting.')

    async def complete(self, path: Path, manifest: dict) -> StepResult:
        from orchestrator.claude_design import canvas_url
        url = canvas_url(path) or self.state.get('canvas_url')
        screens = len(manifest['screens'])
        self.state.update(status='complete', canvas_url=url, screens=screens,
                          message=f'{screens} screens ready for review.')
        await self.save('Claude Design finished')
        summary = (f"Claude Design wrote {screens} screen{'s' if screens != 1 else ''} to {self.state['relative']}."
                   + (f' Canvas: {url}' if url else ''))
        self.results[self.step.step_id] = {
            'status': 'done', 'summary': summary,
            'outputs': {'design_folder': str(path), 'canvas_url': url or '', 'screens': str(screens),
                        'decisions': read_decisions(path)},
            'findings': [], 'artifacts': {'claude_design': str(path)}, 'questions': [], 'next': None, 'legacy': False}
        visits = dict(self.ctx.variables.get('_graph_visits') or {})
        visits[self.step.step_id] = visits.get(self.step.step_id, 0) + 1
        return StepResult(True, output={'_graph': self.results, '_graph_visits': visits, STATE_KEY: self.state,
                                        f'{self.step.step_id}_summary': summary},
                          next_step=self.step.table.get('done') or '__end__')


async def run_design_node(step, ctx, results) -> StepResult:
    from orchestrator.workflows.graph import render_template
    run = DesignRun(step, ctx, results)
    try:
        folder = normalize_design_brief(ctx.variables.get(DESIGN_FILE_VARIABLE))
    except ValueError as exc:
        return run.fail(str(exc))
    variables = {**ctx.variables, 'design_folder': relative_folder(folder)}
    prompt = launch_prompt(folder, render_template(step.node.get('instructions', ''), variables, results))
    await run.start(folder, prompt)
    return await run.watch(folder)
