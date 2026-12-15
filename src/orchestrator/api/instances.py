"""Checkout-owned development instances built from each worktree's Docker setup."""
from __future__ import annotations

import asyncio
from pathlib import Path

from aiohttp import web

from orchestrator.tasks import Conflict
from orchestrator.dev_setup import DockerProbe, SetupStatus, InstanceError, active_worktree
from orchestrator.docker_runner import DockerRunner
from orchestrator.ports import PortReservations


class Instances:
    def __init__(self, orch, reservations=None, docker=None):
        self.orch = orch
        self.items = {}
        self.starting = set()
        self.lock = asyncio.Lock()
        self.reservations = reservations if reservations is not None else PortReservations()
        self.probe = DockerProbe()
        self.setup = SetupStatus(self.probe)
        self.docker = docker or DockerRunner(self)

    def holds(self, wid):
        item = self.items.get(wid)
        return bool(item and (item['phase'] != 'failed' or item['leftovers']))

    async def describe(self, wid, refresh=False):
        workspace = await self.orch.store.workspace_record(wid)
        if not workspace:
            raise LookupError('Workspace not found')
        root = Path(workspace['path']).resolve()
        return {'services': [], 'failure': None, 'url': None, **self.status(wid),
                'setup': self.setup.get(root, refresh), 'docker': self.probe.refresh(refresh)}

    def status(self, wid):
        item = self.items.get(wid)
        return self.docker.status(item) if item else {'runner': 'docker', 'state': 'stopped'}

    async def stop(self, wid):
        item = self.items.get(wid)
        if not item:
            return
        await self.docker.stop(item)
        self.items.pop(wid, None)

    async def start(self, wid):
        if self.status(wid)['state'] == 'running':
            return self.status(wid)
        workspace = await self.orch.store.workspace_record(wid)
        if not workspace:
            raise LookupError('Workspace not found')
        if workspace['kind'] != 'worktree' or workspace['status'] != 'active':
            raise ValueError('Choose an active worktree to start a test instance.')
        async with self.lock:
            root = await active_worktree(self.orch, wid)
            await self.stop(wid)
            return await self.docker.start(wid, root)


async def _instance(request):
    service = request.app['test_instances']
    wid = request.match_info['workspace_id']
    if request.method == 'GET':
        return web.json_response(await service.describe(wid, request.query.get('refresh') == '1'))
    if request.method == 'DELETE':
        async with service.lock:
            await service.stop(wid)
        return web.json_response(service.status(wid))
    if wid in service.starting or service.status(wid)['state'] in ('building', 'starting'):
        raise Conflict('A test instance is already starting for this worktree. Wait for it to finish, then refresh.')
    service.starting.add(wid)
    try:
        return web.json_response(await service.start(wid))
    finally:
        service.starting.discard(wid)


async def instance(request):
    try:
        return await _instance(request)
    except InstanceError as exc:
        return web.json_response({'error': str(exc), 'kind': exc.kind, 'details': exc.details}, status=exc.status)


def register(app):
    service = Instances(app['orch'])
    app['test_instances'] = service
    # Capture steps prefer a running instance of the task worktree (workflows/capture.py).
    app['orch'].test_instances = service
    app.router.add_route('GET', '/api/workspaces/{workspace_id}/instance', instance)
    app.router.add_route('POST', '/api/workspaces/{workspace_id}/instance', instance)
    app.router.add_route('DELETE', '/api/workspaces/{workspace_id}/instance', instance)

    async def cleanup(app):
        async with service.lock:
            results = await asyncio.gather(*(asyncio.wait_for(service.stop(wid), 150) for wid in list(service.items)), return_exceptions=True)
            for result in results:
                if isinstance(result, BaseException):
                    app.logger.error('Test instance cleanup failed: %s', result)
        await service.setup.close()
        await service.probe.close()
    app.on_shutdown.append(cleanup)
