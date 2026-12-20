"""Persistent repository and workspace navigation."""
from pathlib import Path
from aiohttp import web
from orchestrator.api.filesystem import permitted
from orchestrator.api.tasks import body
from orchestrator.api.submissions import own_task
import asyncio
import os
import sys


async def repositories(request):
    orch = request.app['orch']
    records = await orch.store.repositories()
    for record in records:
        record['available'] = Path(record['main_path']).is_dir()
    return web.json_response({'repositories': records})


async def register_repository(request):
    data = await body(request)
    orch = request.app['orch']
    path = permitted(orch, data.get('path', ''))
    repository = await orch.workspaces.register(str(path))
    await orch.store.register_project(repository['main_path'])
    return web.json_response({'repository': repository}, status=201)


async def workspaces(request):
    orch = request.app['orch']
    rid = request.match_info['repository_id']
    repository = await orch.store.one('SELECT * FROM repositories WHERE repository_id=?', (rid,))
    if not repository:
        raise LookupError('Repository not found')
    if Path(repository['main_path']).is_dir():
        await orch.workspaces.register(repository['main_path'])
    records = await orch.store.workspaces(rid)
    for record in records:
        record['available'] = Path(record['path']).is_dir()
        record['archive'] = await orch.store.one('SELECT * FROM archives WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1', (record['workspace_id'],))
    return web.json_response({'workspaces': records})


async def detail(request):
    store = request.app['orch'].store
    wid = request.match_info['workspace_id']
    record = await store.one('''SELECT w.*, (
        SELECT t.title FROM tasks t WHERE t.workspace_id=w.workspace_id
        ORDER BY t.created_at,t.task_id LIMIT 1
    ) AS originating_task_title FROM workspaces w WHERE w.workspace_id=?''', (wid,))
    if not record:
        raise LookupError('Workspace not found')
    record['available'] = Path(record['path']).is_dir()
    record['archive'] = await store.one('SELECT * FROM archives WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1', (wid,))
    return web.json_response({'workspace': record})


async def design_files(request):
    """Design folders in the workspace checkout, for the task composer selector.

    ``?stage=brief`` lists folders prepared for Claude Design instead."""
    from orchestrator.design_files import discover_design_files
    record = await request.app['orch'].store.workspace_record(request.match_info['workspace_id'])
    if not record:
        raise LookupError('Workspace not found')
    root = Path(record['path'])
    if request.query.get('stage') == 'brief':
        # Folders prepared for Claude Design, for workflows whose design step writes the folder.
        from orchestrator.claude_design import discover_design_briefs
        files = await asyncio.to_thread(discover_design_briefs, root) if root.is_dir() else []
    else:
        files = await asyncio.to_thread(discover_design_files, root) if root.is_dir() else []
    return web.json_response({'files': files})


ITERM_SCRIPT = '''on run argv
    set target to item 1 of argv
    tell application "iTerm2"
        activate
        if (count of windows) = 0 then
            create window with default profile
        else
            tell current window to create tab with default profile
        end if
        tell current session of current window to write text "cd " & quoted form of target
    end tell
end run'''


async def open_terminal(request):
    """Open an iTerm2 tab in the workspace checkout. The path comes from the store, never the client."""
    wid = request.match_info['workspace_id']
    record = await request.app['orch'].store.one('SELECT path FROM workspaces WHERE workspace_id=?', (wid,))
    if not record:
        raise LookupError('Workspace not found')
    if sys.platform != 'darwin':
        raise ValueError('Opening iTerm2 is only supported on macOS.')
    if not Path(record['path']).is_dir():
        raise ValueError('The workspace checkout no longer exists.')
    process = await asyncio.create_subprocess_exec(
        'osascript', '-e', ITERM_SCRIPT, record['path'],
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, stderr = await asyncio.wait_for(process.communicate(), 15)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise ValueError('iTerm2 did not respond. Check that it is installed and allow automation access if macOS asks.')
    if process.returncode != 0:
        raise ValueError(f'Could not open iTerm2: {stderr.decode().strip() or "osascript failed"}')
    return web.json_response({'opened': True})


async def archived_workspaces(request):
    records = await request.app['orch'].store.rows('''SELECT w.*, (
        SELECT t.title FROM tasks t WHERE t.workspace_id=w.workspace_id
        ORDER BY t.created_at,t.task_id LIMIT 1
    ) AS originating_task_title FROM workspaces w
    WHERE w.status IN ('archiving', 'archived') ORDER BY w.path,w.workspace_id''')
    return web.json_response({'workspaces': records})


async def delete(request):
    async def accept():
        instances = request.app['test_instances']
        async with instances.lock:
            if instances.holds(request.match_info['workspace_id']):
                raise ValueError('Stop the test instance before removing this worktree.')
            service = request.app['orch'].archives
            workspace, aid = await service.begin(request.match_info['workspace_id'])
            own_task(request.app, service.execute_archive(workspace, aid))
            return web.json_response({'archive_id': aid, 'status_url': '/api/workspaces/' + workspace['workspace_id'] + '/archive'}, status=202)
    return await asyncio.shield(own_task(request.app, accept()))


async def archive_status(request):
    record = await request.app['orch'].store.one('SELECT * FROM archives WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1', (request.match_info['workspace_id'],))
    if not record:
        raise LookupError('Archive operation not found')
    return web.json_response({'archive': record})


async def navigation(request):
    store = request.app['orch'].store
    # Task history is retained on archival. Use its earliest task independently
    # of the capped, nonarchived preview so legacy worktree labels stay stable.
    workspaces = await store.rows('''SELECT w.*, (
        SELECT t.title FROM tasks t WHERE t.workspace_id=w.workspace_id
        ORDER BY t.created_at,t.task_id LIMIT 1
    ) AS originating_task_title FROM workspaces w
    WHERE w.status NOT IN ('archiving', 'archived') ORDER BY w.kind,w.path''')
    for workspace in workspaces:
        workspace['archive'] = await store.one('SELECT * FROM archives WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1', (workspace['workspace_id'],))
    return web.json_response({'repositories': await store.repositories(), 'workspaces': workspaces,
        'tasks': await store.rows('''WITH eligible_tasks AS (
            SELECT t.* FROM tasks t JOIN workspaces w ON w.workspace_id=t.workspace_id
            WHERE t.archived_at IS NULL AND w.status NOT IN ('archiving', 'archived')
        ) SELECT * FROM eligible_tasks WHERE (
            status='waiting_input' OR task_id IN (
                SELECT task_id FROM (SELECT task_id, ROW_NUMBER() OVER (
                    PARTITION BY workspace_id ORDER BY created_at DESC,task_id DESC
                ) AS position FROM eligible_tasks) WHERE position<=20
            )) ORDER BY created_at DESC,task_id DESC''')})


def resume_cleanup(request, operation):
    if (operation and operation.get('archive_after_merge') and
            operation['state'] in {'merged', 'already_integrated'} and
            operation.get('cleanup_status') in {'pending', 'running'}):
        own_task(request.app, request.app['orch'].merges.cleanup(operation['operation_id'], request.app['test_instances']))


async def execute_merge(request, operation_id):
    service = request.app['orch'].merges
    await service.execute(operation_id)
    await service.cleanup(operation_id, request.app['test_instances'])


async def retry_cleanup(request):
    service = request.app['orch'].merges
    operation = await service.store.merge_operation(request.match_info['operation_id'])
    if not operation or operation['source_workspace_id'] != request.match_info['workspace_id']:
        raise LookupError('Merge operation not found for this workspace')
    if not operation.get('archive_after_merge') or operation['state'] not in {'merged', 'already_integrated'}:
        raise ValueError('Cleanup requires a successful merge and archive operation')
    own_task(request.app, service.cleanup(operation['operation_id'], request.app['test_instances'], retry=True))
    return web.json_response({'operation': operation}, status=202)


async def merge_eligibility(request):
    service = request.app['orch'].merges
    await service.reconcile()
    eligibility = await service.preflight(request.match_info['workspace_id'])
    resume_cleanup(request, eligibility.get('latest_operation'))
    return web.json_response(eligibility)


async def git_cleanup(request):
    """Remove leftover Git state that blocks a merge, after the person confirmed it in the UI."""
    data = await body(request)
    path, code = data.get('path'), data.get('code')
    if not isinstance(path, str) or not path or not isinstance(code, str) or not code:
        raise ValueError('A checkout path and Git state code are required')
    service = request.app['orch'].merges
    eligibility = await service.cleanup_git_state(request.match_info['workspace_id'], path, code)
    return web.json_response(eligibility)


async def merge_status(request):
    service = request.app['orch'].merges
    await service.reconcile()
    operation = await service.store.merge_operation(request.match_info['operation_id'])
    if not operation or request.match_info['workspace_id'] not in {operation['source_workspace_id'], operation['destination_workspace_id']}:
        raise LookupError('Merge operation not found for this workspace')
    resume_cleanup(request, operation)
    operation['recoveries'] = await service.orch.recovery.history(operation_id=operation['operation_id'],
        before=request.query.get('before'), limit=request.query.get('limit', 20))
    return web.json_response({'operation': operation})


async def merge(request):
    data = await body(request)
    async def accept():
        service = request.app['orch'].merges
        await service.reconcile()
        operation, created = await service.begin(request.match_info['workspace_id'], data)
        if created:
            own_task(request.app, execute_merge(request, operation['operation_id']))
        return web.json_response({'operation': operation, 'status_url':
            '/api/workspaces/' + operation['source_workspace_id'] + '/merges/' + operation['operation_id']}, status=202)
    return await asyncio.shield(own_task(request.app, accept()))


async def _main_git(request, *args, timeout=15):
    """Run Git in a registered main checkout without prompting for credentials."""
    record = await request.app['orch'].store.workspace_record(request.match_info['workspace_id'])
    if not record:
        raise LookupError('Workspace not found')
    if record['kind'] != 'main':
        raise ValueError('Only the main checkout can be pushed to origin')
    if not Path(record['path']).is_dir():
        raise ValueError(f"Main checkout is missing: {record['path']}")
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0'}
    proc = await asyncio.create_subprocess_exec('git', *args, cwd=record['path'], env=env, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        raise RuntimeError(f'git {args[0]} timed out after {timeout} seconds')
    return proc.returncode, out.decode(errors='replace').strip(), err.decode(errors='replace').strip()


async def _push_status(request):
    code, branch, _ = await _main_git(request, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    if code:
        return {'branch': None, 'remote': False, 'ahead': 0, 'behind': 0, 'reason': 'The main checkout is on a detached HEAD.'}
    code, _, _ = await _main_git(request, 'remote', 'get-url', 'origin')
    if code:
        return {'branch': branch, 'remote': False, 'ahead': 0, 'behind': 0, 'reason': 'This repository has no origin remote.'}
    code, counts, _ = await _main_git(request, 'rev-list', '--left-right', '--count', f'refs/remotes/origin/{branch}...HEAD')
    if code:  # origin has no copy of this branch yet, so every local commit is new.
        _, ahead, _ = await _main_git(request, 'rev-list', '--count', 'HEAD')
        return {'branch': branch, 'remote': True, 'ahead': int(ahead or 0), 'behind': 0, 'new_branch': True}
    behind, ahead = (int(value) for value in counts.split())
    return {'branch': branch, 'remote': True, 'ahead': ahead, 'behind': behind}


async def push_status(request):
    return web.json_response(await _push_status(request))


async def push(request):
    """Push the main checkout's current branch to origin. Never forces; Git rejects a diverged push."""
    status = await _push_status(request)
    if not status['remote'] or not status['branch']:
        raise ValueError(status.get('reason') or 'Nothing to push')
    branch = status['branch']
    code, out, err = await _main_git(request, 'push', 'origin', f'refs/heads/{branch}:refs/heads/{branch}', timeout=120)
    if code:
        raise RuntimeError(err or out or 'git push failed')
    return web.json_response({**await _push_status(request), 'output': err or out})


async def recover_cleanup(app):
    operations = await app['orch'].store.rows("""SELECT operation_id FROM workspace_merges
        WHERE archive_after_merge=1 AND state IN ('merged','already_integrated')
        AND cleanup_status IN ('pending','running')""")
    for operation in operations:
        own_task(app, app['orch'].merges.cleanup(operation['operation_id'], app['test_instances']))


def register(app):
    app.on_startup.append(recover_cleanup)
    from orchestrator.api.recovery import retry
    app.router.add_post('/api/workspaces/{workspace_id}/recoveries/{incident_id}/retry', retry)
    app.router.add_post('/api/workspaces/{workspace_id}/merges/{operation_id}/cleanup', retry_cleanup)
    app.router.add_get('/api/workspaces/{workspace_id}/merge', merge_eligibility)
    app.router.add_post('/api/workspaces/{workspace_id}/git-cleanup', git_cleanup)
    app.router.add_post('/api/workspaces/{workspace_id}/merge', merge)
    app.router.add_get('/api/workspaces/{workspace_id}/push', push_status)
    app.router.add_post('/api/workspaces/{workspace_id}/push', push)
    app.router.add_get('/api/workspaces/{workspace_id}/merges/{operation_id}', merge_status)
    app.router.add_get('/api/navigation', navigation)
    app.router.add_get('/api/workspaces/archived', archived_workspaces)
    app.router.add_get('/api/workspaces/{workspace_id}', detail)
    app.router.add_get('/api/workspaces/{workspace_id}/design-files', design_files)
    app.router.add_post('/api/workspaces/{workspace_id}/terminal', open_terminal)
    app.router.add_get('/api/workspaces/{workspace_id}/archive', archive_status)
    app.router.add_get('/api/repositories', repositories)
    app.router.add_post('/api/repositories', register_repository)
    app.router.add_get('/api/repositories/{repository_id}/workspaces', workspaces)
    app.router.add_delete('/api/workspaces/{workspace_id}', delete)
