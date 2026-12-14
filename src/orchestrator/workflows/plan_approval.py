"""Durable developer approval, independent of live human-input waiters."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from orchestrator.workflows.steps import Step, StepResult, task_snapshot
from orchestrator.workflows.ux_contract import protocol


PLAN_READING_FORMAT = (
    '\n\nPlan reading format: Return the complete implementation plan as Markdown, '
    'organized into a few descriptive level-two (##) sections. Start each section '
    'with a standalone paragraph formatted **TL;DR:** followed by one or two short '
    'sentences (at most 35 words) explaining the outcome and any material scope '
    'change, risk, or decision needing developer attention. Put implementation '
    'details after that paragraph, using level-three headings where useful. '
    'The developer sees these summaries first and can expand each section. '
    'Keep all files, contracts, dependencies, edge cases, and acceptance criteria '
    'needed by implementers in the detailed text; summaries must not replace them. '
    'Avoid repeating details across sections.'
)


PLAN_SUMMARY_KEY = 'plan_summary'
PLAN_SUMMARY_FORMAT = (
    '\n\nPlain-language summary: Also return outputs.plan_summary for the developer who approves this work. '
    'Write short Markdown under these level-two (##) headings: "What changes for you", "Main steps", '
    '"Shortcuts and risks", "What done means". Use everyday words, about 250 words at most. '
    'Do not include file paths, code identifiers, function signatures, commands or code blocks. '
    'The summary is shown only to the developer and is never passed to other agents. '
    'Keep every other output complete and as detailed as the assignment asks; '
    'the summary must not replace or shorten them.'
)


def recover_plan(state, variables, sources):
    """Expose completed planning output even for a failed first approval entry."""
    if state.get('markdown', '').strip():
        return
    text = str(variables.get(sources[-1]) or '').strip()
    if not text:
        return
    supporting = [str(variables[key]) for key in sources[:-1] if variables.get(key)]
    if supporting:
        from orchestrator.workflows.ux_contract import BLOCK
        text += '\n\n## Supporting planning criteria\n\n' + '\n\n'.join(BLOCK.sub('', item).strip() for item in supporting)
    revise(state, text, state['author'])
    if state.get('error') and state.get('snapshot') is None:
        state['error'] = 'Saved planning output recovered. Approval will verify the selected checkout before starting implementation.'


class PlanApprovalStep(Step):
    def __init__(self, step_id, author_role, sources, targets, next_step, **kwargs):
        super().__init__(step_id, **kwargs)
        self.author_role, self.sources = author_role, sources
        self.targets, self.next_step = targets, next_step

    async def execute(self, ctx):
        state = dict(ctx.variables.get('plan_approval') or {})
        action = ctx.variables.pop('_plan_action', None)
        if not state:
            state = {'kind': 'plan_approval', 'id': uuid.uuid4().hex, 'step_id': self.step_id,
                     'author': self.author_role, 'targets': self.targets, 'snapshot': None,
                     'status': 'rerouting', 'messages': [], 'revisions': [], 'revision': 0,
                     'markdown': ''}
        try:
            if state.get('status') == 'rerouting':
                previous = state
                state = {**previous, 'kind': 'plan_approval', 'id': previous.get('id', uuid.uuid4().hex),
                         'step_id': self.step_id, 'author': self.author_role, 'targets': self.targets,
                         'snapshot': None, 'status': 'waiting', 'messages': previous.get('messages', []),
                         'revisions': previous.get('revisions', [])}
                state['markdown'] = ''
            recover_plan(state, ctx.variables, self.sources)
            # Recovery must remain possible even when the checkout cannot be read.
            if action and action['action'] == 'send_back':
                state.update(status='rerouting', error=None)
                return StepResult(True, {'plan_approval': state, 'approved_plan': '',
                    'planning_targets': list(self.targets), 'planning_feedback': action['message'] + '\n\nCurrent developer draft:\n' + state['markdown']}, next_step=action['target'])
            snapshot = await task_snapshot(ctx, require_clean=False)
            if state.get('snapshot') is None and not action:
                state['snapshot'] = snapshot
                from orchestrator.recovery import checkout_evidence
                state['checkout_evidence'] = await checkout_evidence(ctx)
            if action:
                recovering_chat = action['action'] == 'chat' and state.get('snapshot') is None
                if snapshot != state.get('snapshot') and not recovering_chat:
                    recovery = getattr(ctx.registry, 'workflow_recovery', None)
                    if recovery is None:
                        raise ValueError('Checkout changed since planning. Send feedback to a planning agent to refresh the plan.')
                    from orchestrator.recovery import checkout_evidence
                    current = await checkout_evidence(ctx)
                    decision = await recovery.assess(ctx, self.step_id, 'Checkout changed since planning',
                        {'previous': state.get('checkout_evidence'), 'current': current,
                         'snapshot': snapshot, 'previous_snapshot': state.get('snapshot'),
                         'saved_plan': state['markdown'],
                         'approval_revision': state['revision']}, allow_continue=True)
                    if await task_snapshot(ctx, require_clean=False) != snapshot:
                        raise ValueError('Checkout changed during assistant assessment. Retry approval against the latest files.')
                    if decision['decision'] == 'replan':
                        await ctx.store.write("UPDATE workflow_recoveries SET status='replanning' WHERE incident_id=?", (decision['incident_id'],))
                        state.update(status='rerouting', error=None)
                        return StepResult(True, {'plan_approval': state, 'approved_plan': '',
                            '_plan_action': None, 'planning_targets': list(self.targets),
                            'planning_feedback': decision['summary'] + '\n' + decision['next_action']
                            + '\nPreserve the developer draft and agreed scope:\n' + state['markdown']},
                            next_step=next((key for key in self.targets if key == 'plan'), next(iter(self.targets))))
                    if decision['decision'] != 'continue':
                        raise ValueError(decision['summary'] + '\nNext step: ' + decision['next_action'])
                    state['snapshot'] = snapshot
                    state['checkout_evidence'] = current
                    await ctx.store.write("UPDATE workflow_recoveries SET status='recovered' WHERE incident_id=?", (decision['incident_id'],))
                if action['action'] == 'approve':
                    if not state.get('markdown', '').strip():
                        raise ValueError('Save a nonempty plan before approving')
                    if ctx.variables.get('_ux_policy_version'):
                        from orchestrator.workflows.ux_contract import validate_approval
                        state['ux_plan_id'] = validate_approval({**ctx.variables, 'plan_approval': state}, ctx.run_id)
                    projection = {}
                    target = self.next_step
                    if ctx.variables.get('_ux_policy_version'):
                        from orchestrator.workflows.ux_contract import approve_mapping
                        projection['ux_contract'] = approve_mapping(ctx.variables, state)
                        resume = projection['ux_contract'].get('resume_target')
                        if resume is not None and resume not in {'review', 'verify'}:
                            raise ValueError('Unsupported engine-owned post-approval resume destination')
                        target = resume or target
                        projection['ux_contract']['resume_target'] = None
                    state.update(status='approved', approved_revision=state['revision'])
                    return StepResult(True, {**projection, '_ux_resume_review': None,
                        'plan_approval': state, 'approved_plan': state['markdown']}, next_step=target)
                if action['action'] == 'chat':
                    agent = ctx.get_agent_for_role(self.author_role)
                    thread = await ctx.acquire_thread(agent, self.step_id + '-discussion', cwd=ctx.variables.get('cwd'))
                    await ctx.persist_step_thread(agent, thread)
                    message = ('Discuss the plan; do not edit repository files or approve implementation. '
                        'Return only a JSON object with reply (string) and markdown (complete revised plan string, or null if unchanged). '
                        'Preserve developer edits and original intent; make substitutions and scope reductions explicit.\nOriginal request:\n'
                        + ctx.variables['task_description'] + '\nCurrent plan:\n' + state['markdown']
                        + '\nDiscussion:\n' + json.dumps(state['messages'])
                        + (protocol('architecture_mapping') if ctx.variables.get('_ux_policy_version') else '')
                        + PLAN_READING_FORMAT + '\nKeep the required JSON response envelope; apply the plan reading format inside its markdown string only.')
                    result = await discussion_turn(ctx, agent, thread, message)
                    if not isinstance(result.get('reply'), str) or not (result.get('markdown') is None or isinstance(result['markdown'], str) and result['markdown'].strip()):
                        raise ValueError('Plan author returned an invalid response; saved draft retained')
                    state['snapshot'] = snapshot
                    state['messages'].append({'role': 'assistant', 'text': result['reply']})
                    if result.get('markdown'):
                        revise(state, result['markdown'], self.author_role)
            state.update(status='waiting', error=None)
        except (ValueError, RuntimeError, OSError, TypeError, AttributeError) as exc:
            state.update(status='waiting', error=str(exc))
        return StepResult(True, {'plan_approval': state, '_plan_action': None}, pause_reason='waiting_for_plan_approval')


def append_revision(state, payload, author, field='markdown'):
    state['revision'] = state.get('revision', 0) + 1
    state[field] = payload[field]
    state.pop('ux_plan_id', None)
    state.pop('approved_revision', None)
    state.setdefault('revisions', []).append({**payload, 'revision': state['revision'],
        'author': author, 'at': datetime.now(timezone.utc).isoformat()})


def revise(state, markdown, author):
    append_revision(state, {'markdown': markdown}, author)


def parse_discussion_reply(text):
    candidates = [text] + list(reversed(re.findall(r'```json\s*([\s\S]*?)```', text)))
    start, end = text.find('{'), text.rfind('}')
    if start >= 0 and end > start:
        candidates.append(text[start:end + 1])
    for candidate in candidates:
        try:
            result = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(result, dict) and isinstance(result.get('reply'), str):
            return result
    raise ValueError('The author returned an invalid discussion response; saved draft retained')


async def discussion_turn(ctx, agent, thread, message):
    before = await task_snapshot(ctx, require_clean=False)
    response = await agent.send_message(thread, message)
    if await task_snapshot(ctx, require_clean=False) != before:
        raise ValueError('Checkout changed during the discussion')
    if not response.ok:
        raise ValueError(response.error or 'Discussion failed')
    return parse_discussion_reply(response.full_text)


async def action(request):
    import asyncio
    from orchestrator.api.submissions import own_task
    return await asyncio.shield(own_task(request.app, _accept_action(request)))


async def _accept_action(request):
    """Accept a revision-bound developer operation and durably queue execution."""
    from aiohttp import web
    from orchestrator.tasks import Conflict
    orch = request.app['orch']
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object')
    kind = data.get('action')
    if kind not in {'save', 'chat', 'send_back', 'approve'}:
        raise ValueError('Unknown plan action')
    key = data.get('idempotency_key')
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ValueError('An idempotency key is required')
    tid = request.match_info['task_id']
    async with orch.tasks.accept_lock:
        task = await orch.store.task(tid)
        if not task:
            raise LookupError('Task not found')
        row = await orch.store.one('SELECT run_id FROM workflow_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1', (tid,))
        if not row:
            raise Conflict('Task has no workflow')
        run = await orch.store.get_workflow_run(row['run_id'])
        variables = run.state.get('checkpoint', {}).get('variables', {})
        state = variables.get('plan_approval')
        if not state or data.get('approval_id') != state['id']:
            raise Conflict('Plan approval is no longer active')
        prior = state.setdefault('actions', {}).get(key)
        if prior:
            if prior != data:
                raise Conflict('Action identity already used for different content')
            return web.json_response({'status': 'accepted'})
        if task['status'] != 'waiting_input' or task['archived_at'] or run.state.get('phase') != 'waiting_for_plan_approval' or tid in orch.tasks.running:
            raise Conflict('Plan is busy or no longer awaiting approval')
        workspace = await orch.store.workspace_record(task['workspace_id'])
        if workspace['status'] != 'active':
            raise Conflict('Workspace is merging or unavailable')
        workflow = orch.workflows.get(run.workflow_name)
        if workflow is None:
            raise Conflict(f'Unknown workflow: {run.workflow_name}. Start a new task with an available workflow.')
        step = workflow.get_step(state['step_id'])
        if not isinstance(step, PlanApprovalStep):
            raise Conflict('Plan approval definition is no longer available; restart this task')
        recover_plan(state, variables, step.sources)
        if data.get('revision') != state['revision']:
            raise Conflict('Plan revision changed. Your draft is retained; load the latest revision.')
        if kind == 'send_back' and data.get('target') not in step.targets:
            raise ValueError('Invalid planning target')
        if kind in {'chat', 'send_back'} and (not isinstance(data.get('message'), str) or not data['message'].strip()):
            raise ValueError('Feedback is required')
        if kind == 'approve' and workflow.ux_policy_version:
            from orchestrator.workflows.ux_contract import validate_approval
            validate_approval(variables, run.run_id)
        if kind == 'approve' and state.get('snapshot') is None:
            # Older gates could fail before recording their first snapshot (for
            # example, on a dirty main checkout). Bind this explicit approval to
            # the current checkout, then let task-owned execution verify it again
            # under the workspace lease before implementation can start.
            from types import SimpleNamespace
            if not state.get('markdown', '').strip():
                raise ValueError('Save a nonempty plan before approving')
            state['snapshot'] = await task_snapshot(SimpleNamespace(variables=variables), require_clean=False)
            state['error'] = None
        if kind == 'save':
            if not isinstance(data.get('markdown'), str) or not data['markdown'].strip():
                raise ValueError('Plan cannot be empty')
            revise(state, data['markdown'], 'developer')
        else:
            if kind in {'chat', 'send_back'}:
                state['messages'].append({'role': 'developer', 'text': data['message']})
            variables['_plan_action'] = data
            state['status'] = 'queued'
            run.status = 'accepted'
            run.state['phase'] = 'accepted'
        state['actions'][key] = data
        run.state['variables'] = variables
        run.state['final_variables'] = variables
        async with orch.store.transaction() as db:
            current = await (await db.execute('SELECT updated_at FROM workflow_runs WHERE run_id=?', (run.run_id,))).fetchone()
            latest = await (await db.execute('SELECT status FROM tasks WHERE task_id=?', (tid,))).fetchone()
            if current['updated_at'] != run.updated_at or latest['status'] != 'waiting_input':
                raise Conflict('Plan changed while accepting this action; refresh before retrying')
            await db.execute('UPDATE workflow_runs SET status=?,state_json=?,updated_at=? WHERE run_id=?',
                (run.status, json.dumps(run.state), datetime.now(timezone.utc).isoformat(), run.run_id))
            if kind != 'save':
                await db.execute("UPDATE tasks SET status='queued',phase='Plan action queued' WHERE task_id=?", (tid,))
        if kind != 'save':
            orch.tasks.schedule(tid, orch.tasks.execute(tid, continuation=run))
        return web.json_response({'status': 'saved' if kind == 'save' else 'accepted'}, status=200 if kind == 'save' else 202)
