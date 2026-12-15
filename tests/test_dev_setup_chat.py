"""Proposal parsing and read-only chat contracts, without a provider process."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator import dev_setup_chat as chat


class ProposalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)

    def test_nested_fences_and_missing_close(self):
        text = 'Proposed.\n```dev-setup\n=== Dockerfile ===\nRUN echo ok\n```\n# nested\n```\n'
        visible, files, error = chat.split_setup(text)
        self.assertEqual('Proposed.', visible)
        self.assertIn('# nested', files[0]['content'])
        self.assertIsNone(error)
        self.assertIsNotNone(chat.split_setup('```dev-setup\n=== compose.yaml ===\nx')[2])

    async def test_flags_and_validation(self):
        folder = self.root / '.orch/dev'
        folder.mkdir(parents=True)
        (folder / 'compose.yaml').write_text('old')
        proposed = [{'path': 'compose.yaml', 'content': 'new'}, {'path': 'Dockerfile', 'content': 'FROM node:22'}]
        with patch.object(chat, 'compose_config', AsyncMock(return_value={'ok': False, 'errors': 'bad yaml', 'unavailable': False})):
            checked, problems, warnings = await chat.check_files(self.root, proposed)
        self.assertTrue(checked[0]['exists'])
        self.assertTrue(checked[0]['changed'])
        self.assertFalse(checked[1]['exists'])
        self.assertEqual('compose.yaml', problems[0]['path'])
        self.assertFalse(warnings)
        self.assertEqual('old', (folder / 'compose.yaml').read_text())
        self.assertFalse((folder / 'Dockerfile').exists())

    async def test_bad_paths_duplicates_and_missing_compose(self):
        for proposed in ([{'path': '../x', 'content': 'bad'}], [{'path': 'x', 'content': 'a'}] * 2,
                         [{'path': 'Dockerfile', 'content': 'FROM node:22'}]):
            _, problems, _ = await chat.check_files(self.root, proposed)
            self.assertTrue(problems)

    async def test_docker_unavailable_is_a_warning(self):
        with patch.object(chat, 'compose_config', AsyncMock(return_value={'ok': False, 'errors': 'not installed', 'unavailable': True})):
            checked, problems, warnings = await chat.check_files(self.root, [{'path': 'compose.yaml', 'content': 'services: {}'}])
        self.assertTrue(checked)
        self.assertFalse(problems)
        self.assertTrue(warnings)

    async def test_read_only_command_checkout_and_opt_in_log(self):
        orch = SimpleNamespace(
            store=SimpleNamespace(workspace_record=AsyncMock(return_value={'kind': 'worktree', 'status': 'active', 'path': str(self.root)})),
            roles={chat.ROLE: SimpleNamespace(backend='claude', model='model', effort='medium', system_prompt='scope')})
        logs = self.root / 'logs'
        logs.mkdir()
        (logs / 'instance.log').write_text('unique build error')
        instances = SimpleNamespace(items={'wt': {'directory': logs, 'failure': {'kind': 'build', 'message': 'failed'}}})
        for include in (False, True):
            run = AsyncMock(return_value=(0, json.dumps({'result': 'Read the manifests.'}), ''))
            with patch.object(chat, '_run', run):
                result = await chat.chat(orch, instances, 'wt', {'messages': [{'role': 'user', 'content': 'Prepare setup'}], 'include_log': include})
            command, cwd = run.call_args.args
            self.assertEqual(str(self.root.resolve()), cwd)
            self.assertEqual('Read,Grep,Glob', command[command.index('--tools') + 1])
            self.assertEqual('Read,Grep,Glob', command[command.index('--allowedTools') + 1])
            self.assertEqual(include, 'unique build error' in command[-1])
            self.assertEqual(include, result['log_included'])
            self.assertFalse((self.root / '.orch').exists())
