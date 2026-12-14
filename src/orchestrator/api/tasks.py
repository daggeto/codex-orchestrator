"""Repository-centered task HTTP contracts."""
from __future__ import annotations

import asyncio
import json
from aiohttp import web

from orchestrator.api.submissions import own_task
from orchestrator.api.projections import public_workflow
from orchestrator.tasks import Conflict


async def body(request):
    value = await request.json()
    if not isinstance(value, dict):
        raise ValueError('Expected a JSON object')
    return value


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except Conflict as exc:
        return web.json_response({'error': str(exc), 'details': getattr(exc, 'details', None)}, status=409)
    except LookupError as exc:
        return web.json_response({'error': str(exc)}, status=404)
    except (ValueError, TypeError, OSError, RuntimeError) as exc:
        return web.json_response({'error': str(exc)}, status=400)


async def submit(request):
    data = await body(request)
    settings = data.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('settings must be an object')
    store = request.app['orch'].store
    workspace = await store.workspace_record(data.get('workspace_id'))
    if not workspace:
        raise LookupError('Workspace not found')
    if data.get('repository_id') and workspace['repository_id'] != data['repository_id']:
        raise ValueError('Workspace does not belong to repository')
    source_pr = await pull_request_source(store, workspace, settings)
    async def accept():
        task = await request.app['orch'].tasks.submit(workspace['workspace_id'], data.get('prompt'), data.get('kind', 'workflow'),
                                                    settings, data.get('isolation', 'auto'), data.get('idempotency_key'), data.get('attachment_ids'), data.get('draft_id'))
        if source_pr and source_pr['brief']:
            own_task(request.app, clear_brief_label(request.app['orch'], task['task_id'], source_pr['repo_path'], source_pr['number']))
        return web.json_response({'task_id': task['task_id'], 'status_url': '/api/tasks/' + task['task_id']}, status=202)
    return await asyncio.shield(own_task(request.app, accept()))


async def pull_request_source(store, workspace, settings):
    """Resolve a GitHub PR task source and pin it to the PR head branch."""
    selection = settings.get('github_pr')
    if selection is None:
        return None
    if not isinstance(selection, dict):
        raise ValueError('github_pr must be an object')
    from orchestrator import github
    repository = await store.one('SELECT * FROM repositories WHERE repository_id=?', (workspace['repository_id'],))
    try:
        number = int(selection.get('number'))
        source = await github.brief_sources(repository['main_path'], number)
    except github.Unavailable as exc:
        raise Conflict(str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid pull request number') from exc
    if source['state'] != 'open' or source['cross_repository']:
        raise Conflict('Only open pull requests from this repository can start a task')
    if settings.get('checkout') == 'existing' and settings.get('base_branch') != source['head']:
        raise ValueError('Selected branch does not match the pull request head branch')
    # The service stores what the workflow needs; the brief body is read at execution.
    settings['github_pr'] = {'number': number, 'url': source['url'], 'head': source['head'],
                             'brief': bool(selection.get('brief')) and source['brief'],
                             'files': source['files'], 'body': source['body'], 'title': source['title']}
    return {**settings['github_pr'], 'repo_path': repository['main_path']}


async def clear_brief_label(orch, task_id, repo_path, number):
    """Remove the brief label once a task starts from the PR; failures stay visible."""
    import json
    from orchestrator import github
    from orchestrator.state.models import now
    if await orch.store.one("SELECT id FROM task_events WHERE task_id=? AND kind='github.label_removed'", (task_id,)):
        return
    try:
        await github.remove_label(repo_path, number)
        kind, payload = 'github.label_removed', {'number': number, 'label': github.BRIEF_LABEL}
    except (RuntimeError, OSError, github.Unavailable) as exc:
        kind, payload = 'github.label_failed', {'number': number, 'label': github.BRIEF_LABEL, 'error': str(exc)}
    await orch.store.append_events([(task_id, None, None, None, None, kind, json.dumps(payload), now())])


# Task detail is refetched whenever the task changes, so it carries only what the
# page renders. Step outputs load on demand from step_output().
def slim_step(step):
    step = dict(step)
    output = step.pop('output', None)
    step['output_bytes'] = len(json.dumps(output, ensure_ascii=False)) if output else 0
    return step


def slim_agent(agent):
    return {key: value for key, value in agent.items() if key != 'config'}


def slim_workflow(workflow):
    """Drop the copies of run variables that the run state repeats."""
    if not workflow or not isinstance(workflow.get('state'), dict):
        return workflow
    state = dict(workflow['state'])
    checkpoint = state.get('checkpoint')
    final, current = state.get('final_variables'), state.get('variables')
    if isinstance(checkpoint, dict) and 'variables' in checkpoint and checkpoint['variables'] in (final, current):
        state['checkpoint'] = {key: value for key, value in checkpoint.items() if key != 'variables'}
    if final is not None and current == final:
        state.pop('variables')
    return {**workflow, 'state': state}


async def step_output(request):
    tid = request.match_info['task_id']
    row = await request.app['orch'].store.one(
        'SELECT output_json FROM step_executions WHERE task_id=? AND execution_id=?', (tid, request.match_info['execution_id']))
    if not row:
        raise LookupError('Step not found')
    return web.json_response({'output': public_workflow(row['output'])})


async def detail(request):
    orch = request.app['orch']
    tid = request.match_info['task_id']
    task = await orch.store.task(tid)
    if not task:
        raise LookupError('Task not found')
    from orchestrator.api.attachments import public
    agents = await orch.store.task_agents(tid)
    for agent in agents:
        runtime = orch.registry.get_agent(agent['agent_id'])
        agent['activity'] = runtime.activity if runtime else {'state': 'idle', 'threads': [], 'error': None}
    from orchestrator.api.scope import presentation
    workflow = await orch.store.one('SELECT * FROM workflow_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1', (tid,))
    variables = workflow['state'].get('checkpoint', {}).get('variables', {}) if workflow else {}
    plan = variables.get('plan_approval')
    if plan:
        from orchestrator.workflows.plan_approval import PlanApprovalStep, recover_plan
        definition = orch.workflows.get(workflow['workflow_name'])
        step = definition.get_step(plan['step_id']) if definition else None
        if isinstance(step, PlanApprovalStep):
            recover_plan(plan, variables, step.sources)
    from orchestrator.api.workflow_progress import presentation as workflow_progress
    steps = await orch.store.rows('SELECT * FROM step_executions WHERE task_id=? ORDER BY created_at', (tid,))
    from orchestrator.api.failure_recovery import presentation as failure_recovery
    recovery = failure_recovery(task, workflow, steps)
    progress = await workflow_progress(orch, task, workflow, agents, steps)
    return web.json_response(public_workflow({'failure_recovery': recovery, 'task': task, 'agents': [slim_agent(a) for a in agents],
        'workflow': slim_workflow(workflow),
        'workflow_progress': progress,
        'scope_split': await presentation(orch, task, workflow),
        'steps': [slim_step(s) for s in steps],
        'attachments': [public(row) for row in await orch.store.rows('SELECT * FROM attachments WHERE task_id=? ORDER BY created_at,attachment_id', (tid,))],
        'messages': await orch.store.rows('SELECT m.*, (SELECT json_group_array(attachment_id) FROM (SELECT attachment_id FROM message_attachments WHERE message_id=m.message_id ORDER BY position)) AS attachment_ids_json FROM task_messages m WHERE task_id=? ORDER BY created_at', (tid,)),
        'plan_approval': plan,
        'claude_design': variables.get('_claude_design'),
        'recoveries': await orch.recovery.history(task_id=tid),
        'pending_input': await orch.store.pending_inputs(tid)}))


async def history(request):
    store = request.app['orch'].store
    wid = request.match_info['workspace_id']
    if not await store.workspace_record(wid):
        raise LookupError('Workspace not found')
    return web.json_response(await task_listing(request, workspace_id=wid, default_archive='all'))


async def task_listing(request, workspace_id=None, default_archive='exclude'):
    return await request.app['orch'].store.task_page(
        workspace_id=workspace_id or request.query.get('workspace_id'),
        repository_id=request.query.get('repository_id'), status=request.query.get('status'),
        archived=request.query.get('archived', default_archive),
        before=request.query.get('before') or None, limit=int(request.query.get('limit', 50)))


async def listing(request):
    return web.json_response(await task_listing(request))


async def archive(request):
    data = await body(request)
    if type(data.get('archived')) is not bool:
        raise ValueError('archived must be a boolean')
    task = await request.app['orch'].tasks.set_archived(request.match_info['task_id'], data['archived'])
    return web.json_response({'task': task})


async def message(request):
    data = await body(request)
    await asyncio.shield(own_task(request.app, request.app['orch'].tasks.send_message(request.match_info['task_id'], data.get('message', ''), data.get('attachment_ids'), data.get('draft_id'), data.get('idempotency_key'))))
    return web.json_response({'status': 'queued'}, status=202)


async def complete(request):
    await request.app['orch'].tasks.complete(request.match_info['task_id'])
    return web.json_response({'status': 'completed'})


async def cancel(request):
    orch = request.app['orch']
    tid = request.match_info['task_id']
    if not await orch.store.task(tid):
        raise LookupError('Task not found')
    await orch.tasks.cancel(tid)
    return web.json_response({'status': 'cancelled'})


async def resolve(request):
    data = await body(request)
    if 'response' not in data:
        raise ValueError('A response is required')
    await asyncio.shield(own_task(request.app, request.app['orch'].tasks.resolve_input(request.match_info['request_id'], data['response'], data.get('attachment_ids'), data.get('draft_id'))))
    return web.json_response({'status': 'resolved'})


async def review_action(request):
    data = await body(request)
    await asyncio.shield(own_task(request.app, request.app['orch'].tasks.review_action(request.match_info['request_id'], data)))
    return web.json_response({'status': 'accepted'}, status=202)


async def events(request):
    store = request.app['orch'].store
    aid = request.match_info['agent_id']
    agent = await store.one('SELECT * FROM agents WHERE agent_id=?', (aid,))
    if not agent:
        raise LookupError('Agent not found')
    rows = await store.events(aid, int(request.query.get('after', 0)), int(request.query.get('limit', 200)), request.query.get('task_id'))
    # Assessment threads are private even when saved by versions that persisted
    # the full prompt. Project at read time; never rewrite durable evidence.
    from orchestrator.transcripts import private_assessment_payload
    assessments = await store.rows('SELECT thread_id FROM workflow_recoveries WHERE agent_id=? '
        'UNION SELECT thread_id FROM recovery_attempts WHERE agent_id=? AND action=?',
        (aid, aid, 'Assess blocker against saved plan and source'))
    private_threads = {row['thread_id'] for row in assessments if row['thread_id']}
    rows = [{**row, 'payload': private_assessment_payload(row['kind'], row['payload'])}
            if row['thread_id'] in private_threads else row for row in rows]
    return web.json_response({'agent': agent, 'events': rows, 'next_cursor': rows[-1]['id'] if rows else int(request.query.get('after', 0))})


async def recoveries(request):
    orch = request.app['orch']
    tid = request.match_info['task_id']
    if not await orch.store.task(tid):
        raise LookupError('Task not found')
    return web.json_response({'recoveries': await orch.recovery.history(task_id=tid,
        before=request.query.get('before'), limit=request.query.get('limit', 20))})


def register(app):
    from orchestrator.api.recovery import retry
    app.router.add_post('/api/tasks/{task_id}/recoveries/{incident_id}/retry', retry)
    app.router.add_get('/api/tasks/{task_id}/recoveries', recoveries)
    from orchestrator.workflows.plan_approval import action as plan_action
    app.router.add_post('/api/tasks/{task_id}/plan-approval/actions', plan_action)
    from orchestrator.api.scope import start as start_scope_task, prepare_options
    app.router.add_post('/api/tasks/{task_id}/scope-options', prepare_options)
    app.router.add_get('/api/tasks', listing)
    app.router.add_post('/api/tasks', submit)
    app.router.add_post('/api/tasks/{task_id}/archive', archive)
    app.router.add_get('/api/tasks/{task_id}', detail)
    app.router.add_get('/api/tasks/{task_id}/steps/{execution_id}/output', step_output)
    app.router.add_post('/api/tasks/{task_id}/messages', message)
    app.router.add_post('/api/tasks/{task_id}/complete', complete)
    app.router.add_post('/api/tasks/{task_id}/cancel', cancel)
    app.router.add_post('/api/tasks/{task_id}/scope-suggestions/{suggestion_id}/start', start_scope_task)
    app.router.add_get('/api/workspaces/{workspace_id}/tasks', history)
    app.router.add_post('/api/input-requests/{request_id}/resolve', resolve)
    app.router.add_post('/api/input-requests/{request_id}/actions', review_action)
    app.router.add_get('/api/agents/{agent_id}/events', events)
