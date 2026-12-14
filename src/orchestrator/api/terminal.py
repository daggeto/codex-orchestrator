"""Embedded terminal API: a PTY WebSocket per tab plus session listing, output and kill.

Clients send only a workspace id and an opaque session id. The checkout path is
resolved here from the orchestrator's workspace records and confirmed against
`git worktree list`, never taken from the client.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from orchestrator.terminals import TerminalClient, TerminalError, TerminalManager, ensure_directory
from orchestrator.workflows.merge_request import _run

logger = logging.getLogger(__name__)
LOCAL_HOSTS = {'localhost', '127.0.0.1', '::1'}


def manager(app) -> TerminalManager:
    return app['terminals']


def require_local(request: web.Request, *, browser: bool):
    """Reject DNS-rebinding hosts and, for the WebSocket, any untrusted page Origin."""
    if urlsplit('http://' + request.host).hostname not in LOCAL_HOSTS:
        raise web.HTTPForbidden(text='Local Host required')
    origin = request.headers.get('Origin')
    allowed = set(getattr(getattr(request.app['orch'], 'config', None), 'browser_origins', []))
    allowed.add(f'{request.scheme}://{request.host}')
    if (browser and not origin) or (origin and origin not in allowed):
        raise web.HTTPForbidden(text='Untrusted browser Origin')


async def resolve_workspace(orch, workspace_id: str) -> dict:
    """Map a workspace id to a live checkout that Git still lists as a worktree."""
    if not isinstance(workspace_id, str) or not workspace_id or len(workspace_id) > 64:
        raise TerminalError('A workspace id is required')
    record = await orch.store.workspace_record(workspace_id)
    if not record:
        raise LookupError('Workspace not found')
    if record['status'] in {'archiving', 'archived'}:
        raise TerminalError('The workspace is archived')
    path = ensure_directory(record['path'])
    output = await _run(path, 'git', 'worktree', 'list', '--porcelain', '-z')
    listed = {str(Path(field[len('worktree '):]).resolve()) for field in output.split('\0') if field.startswith('worktree ')}
    if path not in listed:
        raise TerminalError('The checkout is not a registered Git worktree')
    return {**record, 'path': path}


def workspace_title(record: dict) -> str:
    if record['kind'] == 'main':
        return 'main'
    return record.get('branch') or Path(record['path']).name


async def socket(request: web.Request) -> web.WebSocketResponse:
    require_local(request, browser=True)
    terminals = manager(request.app)
    ws = web.WebSocketResponse(heartbeat=30, max_msg_size=4 * 1024 * 1024)
    await ws.prepare(request)
    try:
        record = await resolve_workspace(request.app['orch'], request.query.get('workspace', ''))
        session, created = await terminals.attach(request.query.get('session', ''), record['workspace_id'],
                                                  record['path'], workspace_title(record))
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        await ws.send_json({'type': 'error', 'message': str(exc)})
        await ws.close(code=4400, message=b'rejected')
        return ws

    client = TerminalClient()
    # Snapshot and subscribe in one step so no output falls between them.
    replay = bytes(session.replay) if not session.tmux else b''
    session.clients.add(client)
    # The client sizes its screen to the PTY before writing the replay: full-screen programs
    # draw diffs at that size and do not repaint when a later resize leaves it unchanged.
    rows, cols = session.size
    await ws.send_json({'type': 'ready', **session.public(), 'created': created,
                        'rows': rows, 'cols': cols, 'replay': bool(replay)})
    if replay:
        await ws.send_bytes(replay)

    async def pump():
        while True:
            message = await client.queue.get()
            if message is None:
                break
            if isinstance(message, bytes):
                await ws.send_bytes(message)
            else:
                await ws.send_json(message)
        await ws.close(code=4000 if not session.alive else 1013)

    sender = asyncio.create_task(pump())
    first_resize = True
    try:
        async for message in ws:
            if message.type == WSMsgType.BINARY:
                terminals.write(session, message.data)
            elif message.type == WSMsgType.TEXT:
                try:
                    control = json.loads(message.data)
                except ValueError:
                    continue
                if not isinstance(control, dict):
                    continue
                if control.get('type') == 'resize' and isinstance(control.get('cols'), int) and isinstance(control.get('rows'), int):
                    terminals.resize(session, control['rows'], control['cols'], redraw=first_resize)
                    first_resize = False
                elif control.get('type') == 'input' and isinstance(control.get('data'), str):
                    terminals.write(session, control['data'].encode())
            elif message.type == WSMsgType.ERROR:
                break
    finally:
        # Detach only. The shell keeps running until it exits or is killed.
        session.clients.discard(client)
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
    return ws


async def list_sessions(request: web.Request) -> web.Response:
    require_local(request, browser=False)
    terminals = manager(request.app)
    return web.json_response({'sessions': await terminals.list(), 'tmux': bool(terminals.tmux)})


async def session_output(request: web.Request) -> web.Response:
    """Recent plain-text output, for app-side parsing of terminal results."""
    require_local(request, browser=False)
    lines = request.query.get('lines', '200')
    if not lines.isdigit():
        raise ValueError('lines must be a positive integer')
    return web.json_response(await manager(request.app).output(request.match_info['session_id'], int(lines)))


async def kill_session(request: web.Request) -> web.Response:
    require_local(request, browser=False)
    found = await manager(request.app).kill(request.match_info['session_id'])
    return web.json_response({'session_id': request.match_info['session_id'], 'killed': found})


async def shutdown(app):
    await manager(app).detach_all()


def register(app: web.Application):
    # Share the orchestrator's manager so sessions that workflows start show up here.
    shared = getattr(app.get('orch'), 'terminals', None)
    app['terminals'] = shared if isinstance(shared, TerminalManager) else TerminalManager()
    app.on_shutdown.append(shutdown)
    app.router.add_get('/api/terminal/ws', socket)
    app.router.add_get('/api/terminal/sessions', list_sessions)
    app.router.add_get('/api/terminal/sessions/{session_id}/output', session_output)
    app.router.add_delete('/api/terminal/sessions/{session_id}', kill_session)
