"""Setup editing stays inside the active checkout, including batch preflight."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from orchestrator.api import dev_setup
from orchestrator import dev_setup as files


class SetupApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name) / 'checkout'
        self.root.mkdir()
        self.workspace = {'kind': 'worktree', 'status': 'active', 'path': str(self.root)}
        self.orch = SimpleNamespace(store=SimpleNamespace(workspace_record=AsyncMock(side_effect=lambda wid: self.workspace)))
        app = web.Application()
        app['orch'] = self.orch
        app['test_instances'] = SimpleNamespace(setup=SimpleNamespace(get=lambda *args, **kwargs: {'state': 'missing'}))
        dev_setup.register(app)
        self.client = TestClient(TestServer(app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()
        self.base = '/api/workspaces/wt/dev-setup'
        self.validation = patch.object(files, 'compose_config', AsyncMock(return_value={'ok': True, 'errors': '', 'unavailable': False}))
        self.validation.start()
        self.addCleanup(self.validation.stop)

    async def test_list_save_read(self):
        response = await self.client.get(self.base)
        self.assertEqual([], (await response.json())['files'])
        response = await self.client.put(self.base + '/files/compose.yaml', json={'content': 'services: {}\n'})
        self.assertEqual(200, response.status)
        self.assertTrue((await response.json())['saved'])
        response = await self.client.get(self.base + '/files/compose.yaml')
        self.assertEqual('services: {}\n', (await response.json())['content'])
        response = await self.client.get(self.base)
        self.assertEqual('compose.yaml', (await response.json())['files'][0]['path'])

    async def test_invalid_compose_is_saved(self):
        with patch.object(files, 'compose_config', AsyncMock(return_value={'ok': False, 'errors': 'bad yaml', 'unavailable': False})):
            response = await self.client.put(self.base + '/files/compose.yaml', json={'content': 'not: [yaml'})
        self.assertEqual(200, response.status)
        self.assertFalse((await response.json())['validation']['ok'])
        self.assertEqual('not: [yaml', files.read_file(self.root, 'compose.yaml'))

    async def test_batch_preflight_rejects_bad_path_without_writes(self):
        for path in ('../outside', '/absolute', 'x/../../outside', 'x\\outside', 'bad\x00file', 'a/b/c/d'):
            with self.subTest(path=path):
                response = await self.client.put(self.base, json={'files': [
                    {'path': 'Dockerfile', 'content': 'FROM node:22'}, {'path': path, 'content': 'unsafe'}]})
                self.assertEqual(400, response.status)
                self.assertTrue((await response.json())['error'].startswith('Not saved.'))
                self.assertFalse((self.root / '.orch/dev/Dockerfile').exists())

    async def test_symlink_escape_and_size(self):
        folder = self.root / '.orch/dev'
        folder.mkdir(parents=True)
        outside = Path(self.scratch.name) / 'outside'
        outside.write_text('keep')
        (folder / 'Dockerfile').symlink_to(outside)
        response = await self.client.put(self.base + '/files/Dockerfile', json={'content': 'replace'})
        self.assertEqual(400, response.status)
        self.assertEqual('keep', outside.read_text())
        (folder / 'Dockerfile').unlink()
        response = await self.client.put(self.base + '/files/Dockerfile', json={'content': 'x' * (files.MAX_FILE_BYTES + 1)})
        self.assertEqual(400, response.status)
        response = await self.client.put(self.base, data='x' * (files.MAX_TOTAL_BYTES + 1))
        self.assertEqual(400, response.status)

    async def test_inactive_worktree(self):
        for state in ('archived', 'merging'):
            self.workspace['status'] = state
            response = await self.client.get(self.base)
            self.assertEqual(400, response.status)
        self.workspace.update(status='active', kind='main')
        response = await self.client.put(self.base + '/files/Dockerfile', json={'content': 'FROM node:22'})
        self.assertEqual(400, response.status)

    async def test_folder_symlink_outside_checkout_is_rejected(self):
        outside = Path(self.scratch.name) / 'external'
        outside.mkdir()
        (self.root / '.orch').symlink_to(outside, target_is_directory=True)
        response = await self.client.put(self.base + '/files/compose.yaml', json={'content': 'services: {}'})
        self.assertEqual(400, response.status)
        self.assertFalse((outside / 'dev').exists())
