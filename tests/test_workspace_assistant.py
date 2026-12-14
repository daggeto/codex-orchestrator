"""Workspace chat contracts. CLI execution is mocked."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator import workspace_assistant as wa

BODY = {'workspace_id': 'w', 'provider': 'claude', 'messages': [{'role': 'user', 'content': 'hi'}]}


def orch_for(path, agents=None, task=None):
    return SimpleNamespace(registry=SimpleNamespace(agents=agents or {}), store=SimpleNamespace(
        workspace_record=AsyncMock(return_value={'workspace_id': 'w', 'path': path, 'status': 'active', 'branch': 'b'}),
        task=AsyncMock(return_value=task)))


class WorkspaceChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = self.dir.name

    def tearDown(self):
        self.dir.cleanup()

    def test_commands_grant_workspace_write(self):
        claude = wa.command('claude', None, None, 'system', 'prompt', '/repo', Path('/tmp/reply'))
        self.assertEqual(claude[claude.index('--permission-mode') + 1], 'acceptEdits')
        self.assertIn('Bash', claude[claude.index('--allowedTools') + 1].split(','))
        self.assertNotIn('--bare', claude)
        self.assertEqual(claude[-2:], ['--', 'prompt'])
        codex = wa.command('codex', None, None, 'system', 'prompt', '/repo', Path('/tmp/reply'))
        self.assertEqual(codex[codex.index('--sandbox') + 1], 'workspace-write')
        self.assertEqual(codex[codex.index('-C') + 1], '/repo')

    def test_changed_reports_new_edited_and_reverted_files(self):
        self.assertEqual(wa.changed({'a': '1', 'b': '1'}, {'a': '2', 'c': '1'}), ['a', 'b', 'c'])

    async def test_busy_agent_in_checkout_blocks_turn(self):
        inside = SimpleNamespace(name='implementer:1234', activity={'threads': [{'workspace': self.path + '/src'}]})
        sibling = SimpleNamespace(name='other', activity={'threads': [{'workspace': self.path + '-sibling'}]})
        with patch.object(wa, '_run', AsyncMock()) as run:
            with self.assertRaisesRegex(wa.WorkspaceBusy, 'implementer:1234'):
                await wa.chat(orch_for(self.path, {'a': inside, 'b': sibling}), BODY)
            run.assert_not_called()
            self.assertEqual(await wa.busy_agents(orch_for(self.path, {'b': sibling}), self.path), [])

    async def test_turn_runs_in_checkout_and_rejects_foreign_task(self):
        with self.assertRaises(LookupError):
            await wa.chat(orch_for(self.path, task={'workspace_id': 'other'}), {**BODY, 'task_id': 't'})
        with patch.object(wa, '_run', AsyncMock(return_value=(0, '{"result": "ok"}', ''))) as run:
            self.assertEqual(await wa.chat(orch_for(self.path), BODY), {'reply': 'ok', 'changed_files': []})
        self.assertEqual(run.call_args.args[1], self.path)

    async def test_turn_survives_disconnect_and_can_be_reattached(self):
        release = asyncio.Event()

        async def slow_run(*args):
            await release.wait()
            return 0, '{"result": "late"}', ''
        with patch.object(wa, '_run', slow_run):
            first = asyncio.create_task(wa.chat(orch_for(self.path), {**BODY, 'turn_id': 't1'}))
            await asyncio.sleep(0)
            first.cancel()  # The browser reloaded mid-turn.
            self.assertEqual(await wa.wait_turn('t1', 0.01), {'status': 'running'})
            with self.assertRaises(wa.WorkspaceBusy):
                await wa.chat(orch_for(self.path), {**BODY, 'turn_id': 't2'})
            release.set()
            self.assertEqual(await wa.wait_turn('t1', 1), {'reply': 'late', 'changed_files': []})
        with self.assertRaises(LookupError):
            await wa.wait_turn('unknown', 0)
