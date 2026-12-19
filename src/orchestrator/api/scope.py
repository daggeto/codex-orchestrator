"""Scope split presentation and explicit, idempotent follow-up task acceptance."""
from __future__ import annotations

import asyncio
import hashlib
import re
import subprocess
from pathlib import Path

from aiohttp import web

from orchestrator.api.submissions import own_task
from orchestrator.tasks import Conflict
from orchestrator.workflows.scope import proposal_key, proposals


def saved_variables(run):
    state = run.get('state') or {}
    return state.get('final_variables') or state.get('variables') or state.get('checkpoint', {}).get('variables') or {}


def saved_proposals(run):
    variables = saved_variables(run)
    raw = variables.get('scope_suggestions')
    if not raw:
        return [], variables.get('scope_suggestions_error', '')
    try:
        return proposals(raw, run['workflow_name']), ''
    except (ValueError, TypeError) as exc:
        return [], str(exc)


async def presentation(orch, task, run):
    if not run:
        return None
    items, error = saved_proposals(run)
    variables = saved_variables(run)
    is_scope = bool(items or error or variables.get('ux_gate_failure')
                    or 'SCOPE_ESCALATION' in str(variables.get('feedback_plan', ''))
                    or 'exceeds the selected workflow' in str(variables.get('checkpoint_reason', '')))
    if not is_scope:
        return None
    options_task = await orch.store.one(
        "SELECT * FROM tasks WHERE json_extract(settings_json,'$.scope_options_origin.run_id')=? ORDER BY created_at DESC LIMIT 1", (run['run_id'],))
    if options_task:
        options_run = await orch.store.one('SELECT * FROM workflow_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1', (options_task['task_id'],))
        if options_run:
            generated, generated_error = saved_proposals({**options_run, 'workflow_name': 'small-change'})
            if generated:
                items, error = generated, ''
            elif generated_error:
                error = generated_error
    # This option carries the original scope, never planner-expanded implementation directions.
    routing = variables.get('routing') or {}
    recommended = routing.get('workflow', 'feature')
    if recommended == 'small-change':
        recommended = 'feature'
    full = {'title': 'Continue the full request in ' + recommended, 'disposition': 'separate',
        'workflow': recommended, 'reason': routing.get('rationale') or 'Broader planning is needed; specialist relevance will be assessed before implementation.',
        'prompt': task['prompt'], 'context': 'Preserve the original approved scope and restrictions. Reassess the retained source report before implementation.',
        'required_inputs': []}
    full['id'] = hashlib.sha256(('full-feature:' + task['prompt']).encode()).hexdigest()[:20]
    full['full_request'] = True
    full['recommended'] = True
    items = [full, *items]
    source = await orch.store.workspace_record(task['workspace_id'])
    destination = await orch.store.one(
        "SELECT * FROM workspaces WHERE repository_id=? AND kind='main'", (source['repository_id'],)
    ) if source else None
    keys = [proposal_key(task['task_id'], run['run_id'], item['id']) for item in items]
    created = await orch.store.rows(
        'SELECT task_id,idempotency_key FROM tasks WHERE idempotency_key IN (' + ','.join('?' for _ in keys) + ')', keys
    ) if keys else []
    launched = {row['idempotency_key']: row['task_id'] for row in created}
    for item, key in zip(items, keys):
        item['task_id'] = launched.get(key)
        definition = orch.workflows.get(item['workflow'])
        item['available'] = bool(definition and definition.publication_policy != 'required')
    variables = saved_variables(run)
    return {
        'run_id': run['run_id'], 'suggestions': items, 'error': error,
        'options_task': {'task_id': options_task['task_id'], 'status': options_task['status']} if options_task else None,
        'source_path': source['path'] if source else None,
        'source_branch': source['branch'] if source else None,
        'source_commit': variables.get('task_commit') or variables.get('task_baseline'),
        'destination_path': destination['path'] if destination else None,
        'can_start': bool(destination and destination['status'] == 'active'
                          and Path(destination['path']).is_dir()
                          and not task['archived_at'] and task['status'] in {'failed', 'interrupted', 'cancelled', 'waiting_input'}
                          and run['status'] in {'failed', 'interrupted', 'cancelled', 'paused'}),
    }


def _analysis(variables):
    """The saved reason this task needed a larger workflow."""
    gate = variables.get('ux_gate_failure') or {}
    parts = [variables.get('feedback_plan') or variables.get('summary') or '',
             gate.get('requirement', '') if isinstance(gate, dict) else '',
             variables.get('checkpoint_reason') or '']
    return '\n\n'.join(str(p).strip() for p in parts if str(p).strip())[:12000]


def _commits(path, base, head):
    """One line per commit the source worktree made, so the new task can reuse them."""
    if not path or not base or not Path(path).is_dir():
        return ''
    try:
        out = subprocess.run(['git', 'log', '--oneline', '--no-decorate', '-n', '50', f'{base}..{head or "HEAD"}'],
                             cwd=path, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    return out.stdout.strip() if out.returncode == 0 else ''


async def start(request):
    # Acceptance belongs to the service even if the client disconnects.
    return await asyncio.shield(own_task(request.app, accept(request)))


async def accept(request):
    from orchestrator.api.tasks import body
    orch = request.app['orch']
    task_id = request.match_info['task_id']
    suggestion_id = request.match_info['suggestion_id']
    data = await body(request)
    run_id = data.get('run_id')
    if not isinstance(run_id, str) or not run_id or not re.fullmatch(r'[a-f0-9]{20}', suggestion_id):
        raise ValueError('A saved run and suggestion are required')
    source = await orch.store.task(task_id)
    if not source:
        raise LookupError('Source task not found')
    key = proposal_key(task_id, run_id, suggestion_id)
    previous = await orch.store.one('SELECT task_id FROM tasks WHERE idempotency_key=?', (key,))
    if previous:
        return web.json_response({'task_id': previous['task_id']}, status=202)
    run = await orch.store.one('SELECT * FROM workflow_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1', (task_id,))
    if not run or run['run_id'] != run_id:
        raise Conflict('The source run changed. Refresh its scope suggestions.')
    view = await presentation(orch, source, run)
    item = next((item for item in (view or {}).get('suggestions', []) if item['id'] == suggestion_id), None)
    if not item:
        raise LookupError('Saved suggestion not found')
    if not view['can_start']:
        raise Conflict('The source must be stopped and unarchived, with an active repository Main workspace')
    if not item['available']:
        if item['workflow'] not in orch.workflows:
            raise ValueError(f"Unknown workflow: {item['workflow']}")
        raise Conflict('The suggested local workflow does not support local-only recovery')
    answers = data.get('answers', [])
    if not isinstance(answers, list) or len(answers) != len(item['required_inputs']) or any(
        not isinstance(answer, str) or not answer.strip() or len(answer) > 16000 for answer in answers
    ):
        raise ValueError('Answer each required question before starting this task')
    prompt = (item['prompt'] + '\n\nContext from the scope split:\n' + item['context']
              + '\n\nScope decision: ' + item['reason']
              + '\nSource task: ' + task_id + '\nSource run: ' + run_id
              + '\nSource checkout: ' + str(view['source_path']) + '\nSource branch: ' + str(view['source_branch'])
              + '\nSource commit at scope checkpoint: ' + str(view['source_commit'] or 'Unavailable; inspect the source report')
              + '\nThis is a separate task in a new worktree from repository Main. Source changes are not automatically copied. '
                'Inspect relevant source commits if needed; do not assume sibling proposals have run. '
                'Follow the repository validation policy. Do not push, publish, or merge.')
    for question, answer in zip(item['required_inputs'], answers):
        prompt += '\n\n' + question + '\n' + answer.strip()
    if item.get('full_request'):
        variables = saved_variables(run)
        analysis = _analysis(variables)
        if analysis:
            prompt += '\n\nAnalysis from the source task:\n' + analysis
        commits = await asyncio.to_thread(_commits, view['source_path'], variables.get('task_baseline'), view['source_commit'])
        if commits:
            prompt += '\n\nCommits already made in the source checkout (cherry-pick or reuse them):\n' + commits
    destination = await orch.store.one(
        "SELECT w.* FROM workspaces w JOIN workspaces source ON source.repository_id=w.repository_id "
        "WHERE source.workspace_id=? AND w.kind='main'", (source['workspace_id'],))
    if not destination:
        raise Conflict('Repository Main workspace is no longer available. Refresh and retry.')
    task = await orch.tasks.submit(
        destination['workspace_id'], prompt, 'workflow',
        {'workflow': item['workflow'], 'feedback_safety': source['settings'].get('feedback_safety', source['settings']['workflow'] == 'feedback' or source['settings']['workflow'].startswith('feedback-')),
         'variables': {'create_mr': False, **({'routing': saved_variables(run)['routing']} if item.get('full_request') and saved_variables(run).get('routing') else {})},
         'scope_origin': {'task_id': task_id, 'run_id': run_id, 'suggestion_id': suggestion_id}},
        isolation='always', idempotency_key=key, copy_from_task_id=task_id)
    return web.json_response({'task_id': task['task_id']}, status=202)


async def prepare_options(request):
    return await asyncio.shield(own_task(request.app, accept_options(request)))


async def accept_options(request):
    from orchestrator.api.tasks import body
    orch = request.app['orch']
    data = await body(request)
    token = data.get('request_id')
    if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', token):
        raise ValueError('A durable request identity is required')
    task = await orch.store.task(request.match_info['task_id'])
    if not task:
        raise LookupError('Source task not found')
    run = await orch.store.one('SELECT * FROM workflow_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1', (task['task_id'],))
    key = 'options-' + hashlib.sha256((task['task_id'] + ':' + token).encode()).hexdigest()[:48]
    prior = await orch.store.one('SELECT task_id FROM tasks WHERE idempotency_key=?', (key,))
    if prior:
        return web.json_response({'task_id': prior['task_id']}, status=202)
    if not run or run['run_id'] != data.get('run_id'):
        raise Conflict('The run changed. Refresh recovery options.')
    view = await presentation(orch, task, run)
    if not view or not view['can_start']:
        raise Conflict('Recovery planning requires a stopped, unarchived task and active repository Main workspace')
    if view['options_task'] and view['options_task']['status'] in {'queued', 'active', 'waiting_input'}:
        raise Conflict('Recovery planning is already running. Open its task instead.')
    source = await orch.store.workspace_record(task['workspace_id'])
    destination = await orch.store.one("SELECT * FROM workspaces WHERE repository_id=? AND kind='main'", (source['repository_id'],))
    result = await orch.tasks.submit(destination['workspace_id'],
        'Prepare recovery options for this approved request. Source task: ' + task['task_id'] + '\n' + task['prompt']
        + '\nSaved source report:\n' + str(saved_variables(run).get('feedback_plan') or saved_variables(run).get('summary') or ''),
        'workflow', {'workflow': 'scope-options', 'variables': {'create_mr': False},
                     'scope_options_origin': {'task_id': task['task_id'], 'run_id': run['run_id']}},
        isolation='always', idempotency_key=key, copy_from_task_id=task['task_id'])
    return web.json_response({'task_id': result['task_id']}, status=202)
