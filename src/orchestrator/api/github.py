"""GitHub pull request state for repositories and worktrees."""
from __future__ import annotations

from pathlib import Path

from aiohttp import web

from orchestrator import github


async def repository(request):
    rid = request.match_info['repository_id']
    record = await request.app['orch'].store.one('SELECT * FROM repositories WHERE repository_id=?', (rid,))
    if not record:
        raise LookupError('Repository not found')
    if not Path(record['main_path']).is_dir():
        raise RuntimeError('Repository checkout is unavailable')
    return record


async def linked(store, repository_id, pulls):
    """Attach the worktree and latest task working on each PR's head branch."""
    workspaces = {row['branch']: row for row in await store.workspaces(repository_id)
                  if row.get('branch') and row['status'] == 'active'}
    for pull in pulls:
        workspace = workspaces.get(pull['head']) if not pull['cross_repository'] else None
        pull['workspace_id'] = workspace['workspace_id'] if workspace else None
        task = await store.one('SELECT task_id,status FROM tasks WHERE workspace_id=? ORDER BY created_at DESC LIMIT 1',
                               (workspace['workspace_id'],)) if workspace else None
        pull['task_id'] = task['task_id'] if task else None
        pull['task_status'] = task['status'] if task else None
    return pulls


async def pull_requests(request):
    record = await repository(request)
    result = await github.list_pull_requests(record['main_path'], request.query.get('refresh') in {'1', 'true'})
    pulls = [dict(pull) for pull in result['pull_requests']]
    branch = request.query.get('branch')
    if branch:
        pulls = [pull for pull in pulls if pull['head'] == branch and not pull['cross_repository']]
    await linked(request.app['orch'].store, record['repository_id'], pulls)
    return web.json_response({**result, 'pull_requests': pulls})


async def brief(request):
    record = await repository(request)
    try:
        number = int(request.match_info['number'])
    except ValueError as exc:
        raise ValueError('Invalid pull request number') from exc
    try:
        return web.json_response({'brief': await github.brief_sources(record['main_path'], number)})
    except github.Unavailable as exc:
        return web.json_response({'error': str(exc)}, status=409)


async def branches(request):
    record = await repository(request)
    result = await github.list_branches(record['main_path'])
    checked_out = {row['branch']: row['workspace_id'] for row in
                   await request.app['orch'].store.workspaces(record['repository_id'])
                   if row.get('branch') and row['status'] == 'active'}
    for branch in result['branches']:
        branch['workspace_id'] = checked_out.get(branch['name'])
    return web.json_response(result)


def register(app):
    app.router.add_get('/api/repositories/{repository_id}/pull-requests', pull_requests)
    app.router.add_get('/api/repositories/{repository_id}/pull-requests/{number}/brief', brief)
    app.router.add_get('/api/repositories/{repository_id}/branches', branches)
