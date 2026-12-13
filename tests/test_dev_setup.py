"""Shared setup file permissions and non-blocking validation retry contracts."""
import asyncio
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from orchestrator import dev_setup as setup


class SetupFileModeTests(unittest.TestCase):
    def test_new_files_are_readable_and_existing_modes_survive_atomic_save(self):
        with tempfile.TemporaryDirectory() as scratch:
            checkout = Path(scratch)
            setup.write_file(checkout, 'Dockerfile', 'FROM node:22\n')
            self.assertEqual(0o644, stat.S_IMODE(setup.resolve_in(checkout, 'Dockerfile').stat().st_mode))
            for mode in (0o755, 0o640, 0o600):
                path = setup.resolve_in(checkout, 'entrypoint.sh')
                path.write_text('#!/bin/sh\necho old\n')
                path.chmod(mode)
                setup.write_file(checkout, 'entrypoint.sh', '#!/bin/sh\necho new\n')
                self.assertEqual(mode, stat.S_IMODE(path.stat().st_mode))
                self.assertIn('echo new', path.read_text())


class SetupStatusTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        setup.write_file(self.root, 'compose.yaml', 'services: {}\n')
        self.now = 0
        self.status = setup.SetupStatus(None, clock=lambda: self.now)
        self.addAsyncCleanup(self.status.close)
        self.validate = AsyncMock(return_value={'ok': False, 'unavailable': True, 'errors': 'Docker not installed'})
        self.patched = patch.object(setup, 'compose_config', self.validate)
        self.patched.start()
        self.addCleanup(self.patched.stop)

    async def finish(self):
        await self.status.tasks[str(self.root)]

    async def test_unchecked_is_returned_until_retry_deadline_and_during_retry(self):
        self.assertEqual('checking', self.status.get(self.root)['state'])
        await self.finish()
        for moment in (0, 3, 6, 14):
            self.now = moment
            self.assertEqual('unchecked', self.status.get(self.root)['state'])
        self.validate.assert_awaited_once()
        self.now = 15
        self.assertEqual('unchecked', self.status.get(self.root)['state'])
        await self.finish()
        self.assertEqual(2, self.validate.await_count)
        self.assertEqual('unchecked', self.status.get(self.root)['state'])
        self.assertEqual('Docker not installed', self.status.get(self.root)['reason'])

    async def test_force_refresh_and_file_change_bypass_retry_deadline(self):
        self.status.get(self.root)
        await self.finish()
        self.assertEqual('checking', self.status.get(self.root, refresh=True)['state'])
        await self.finish()
        self.assertEqual(2, self.validate.await_count)
        setup.write_file(self.root, 'Dockerfile', 'FROM node:22\n')
        self.assertEqual('checking', self.status.get(self.root)['state'])
        await self.finish()
        self.assertEqual(3, self.validate.await_count)

    async def test_repeated_polls_do_not_duplicate_an_inflight_retry(self):
        self.status.get(self.root)
        await self.finish()
        blocked = asyncio.Event()
        async def delayed(*args, **kwargs):
            await blocked.wait()
            return {'ok': False, 'unavailable': True, 'errors': 'still unavailable'}
        self.validate.side_effect = delayed
        self.now = 15
        first = self.status.get(self.root)
        task = self.status.tasks[str(self.root)]
        self.status.get(self.root)
        self.status.get(self.root, refresh=True)
        self.assertIs(task, self.status.tasks[str(self.root)])
        self.assertEqual('unchecked', first['state'])
        blocked.set()
        await task
        self.assertEqual(2, self.validate.await_count)

    async def test_successful_retry_replaces_unchecked_with_ready(self):
        self.status.get(self.root)
        await self.finish()
        self.validate.return_value = {'ok': True, 'unavailable': False, 'errors': '', 'config': {
            'services': {'web': {'ports': [{'target': 3000}]}}}}
        self.now = 15
        self.status.get(self.root)
        await self.finish()
        self.assertEqual('ready', self.status.get(self.root)['state'])
