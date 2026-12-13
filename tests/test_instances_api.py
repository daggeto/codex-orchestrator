"""Test instance lifecycle stays independent of task locks and leases."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from orchestrator.api import instances, tasks, workspaces
from orchestrator.state.store import StateStore
from orchestrator.workspaces import WorkspaceService


class InstancesApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.store = StateStore(root / 'state.db')
        self.addAsyncCleanup(self.store.close)
        await self.store.init()
        await self.store.write("INSERT INTO repositories VALUES ('repo','Repo','/repo','/repo/.git',1,'now','now')")
        await self.store.write("INSERT INTO workspaces VALUES ('main','repo','main','/repo','main','sha','active','now','now')")
        for wid in ('wt', 'wt2'):
            path = root / wid
            path.mkdir()
            await self.store.write(
                "INSERT INTO workspaces VALUES (?,'repo','worktree',?,?,'sha','active','now','now')",
                (wid, str(path), wid))
        await self.store.write(
            "INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,status,phase,settings_json,fingerprint,created_at,updated_at) "
            "VALUES ('task','wt','Task','Prompt','agent','waiting_input','Approval','{}','fp','now','now')")
        await self.store.write(
            "INSERT INTO workspace_leases (workspace_id,task_id,owner_pid,owner_started) VALUES ('wt','task',?,'now')",
            (os.getpid(),))
        orch = SimpleNamespace(store=self.store)
        orch.workspaces = WorkspaceService(orch)
        lock = orch.workspaces.lock('wt')
        await lock.acquire()
        self.addCleanup(lock.release)
        app = web.Application(middlewares=[tasks.errors])
        app['orch'] = orch
        app['submitted_tasks'] = set()
        workspaces.register(app)
        instances.register(app)
        self.service = app['test_instances']
        self.client = TestClient(TestServer(app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()

    async def request(self, method, path):
        async def complete():
            response = await self.client.request(method, path)
            return response.status, await response.json()
        return await asyncio.wait_for(complete(), 5)

    async def test_start_reaches_validation_with_task_lock_and_lease(self):
        status, result = await self.request('POST', '/api/workspaces/wt/instance')
        self.assertEqual(400, status)
        self.assertEqual('setup_missing', result['kind'])
        self.assertFalse(self.service.starting)

    async def test_start_rejects_inactive_worktree_with_task_lock(self):
        for state in ('merging', 'archiving', 'archived'):
            with self.subTest(state=state):
                await self.store.write("UPDATE workspaces SET status=? WHERE workspace_id='wt'", (state,))
                status, result = await self.request('POST', '/api/workspaces/wt/instance')
                self.assertEqual(400, status)
                self.assertEqual('Choose an active worktree to start a test instance.', result['error'])

    async def test_stop_returns_with_task_lock_and_lease(self):
        status, result = await self.request('DELETE', '/api/workspaces/wt/instance')
        self.assertEqual(200, status)
        self.assertEqual('stopped', result['state'])

    async def test_duplicate_start_does_not_queue_or_block_other_worktrees(self):
        self.service.starting.add('wt')
        status, result = await self.request('POST', '/api/workspaces/wt/instance')
        self.assertEqual(409, status)
        self.assertEqual(
            'A test instance is already starting for this worktree. Wait for it to finish, then refresh.',
            result['error'])
        status, result = await self.request('POST', '/api/workspaces/wt2/instance')
        self.assertEqual(400, status)
        self.assertEqual('setup_missing', result['kind'])
        status, result = await self.request('DELETE', '/api/workspaces/wt/instance')
        self.assertEqual(200, status)
        self.assertEqual('stopped', result['state'])

    async def test_removal_refuses_running_instance_and_stop_ignores_task_lock(self):
        process = await asyncio.create_subprocess_exec(
            sys.executable, '-c', 'import time; time.sleep(60)', start_new_session=True)
        self.service.items['wt'] = {
            'directory': Path(self.temp.name), 'url': 'http://127.0.0.1:1',
            'processes': [process], 'ready': True,
        }
        self.addAsyncCleanup(self.service.stop, 'wt')
        status, result = await self.request('DELETE', '/api/workspaces/wt')
        self.assertEqual(400, status)
        self.assertEqual('Stop the test instance before removing this worktree.', result['error'])
        status, result = await self.request('DELETE', '/api/workspaces/wt/instance')
        self.assertEqual(200, status)
        self.assertEqual('stopped', result['state'])
        self.assertIsNotNone(process.returncode)

    async def test_get_never_waits_for_docker(self):
        blocked = asyncio.Event()
        async def hanging_config(*args, **kwargs):
            await blocked.wait()
        root = Path(self.temp.name) / 'wt'
        folder = root / '.orch/dev'
        folder.mkdir(parents=True)
        (folder / 'compose.yaml').write_text('services: {}')
        with patch('orchestrator.dev_setup.compose_config', hanging_config), patch.object(self.service.probe, 'check', hanging_config):
            status, result = await asyncio.wait_for(self.request('GET', '/api/workspaces/wt/instance'), 1)
            self.assertEqual(200, status)
            self.assertEqual('docker', result['runner'])
            self.assertEqual('checking', result['setup']['state'])
            self.assertEqual([], result['services'])
