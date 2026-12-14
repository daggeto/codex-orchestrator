"""Investigator contracts. CLI execution is mocked; no checkout access."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import unittest
from orchestrator.investigate_assistant import chat, split_findings, build_context
from orchestrator.builder_assistant import AssistantError, _command


def test_findings_last_block_and_invalid_block_are_hidden():
    valid = '## Symptom\nBroken\n## Cause\nKnown\n## Evidence\nLog\n## Fix\nRepair'
    reply, findings = split_findings('Answer\n```investigation-findings\nbad\n```\n```investigation-findings\n' + valid + '\n```')
    assert reply == 'Answer'
    assert findings == valid
    assert split_findings('Answer\n```investigation-findings\nbad\n```') == ('Answer', None)


def test_commands_are_read_only():
    claude = _command('claude', None, None, 'system', 'prompt', Path('/tmp/reply'), tools='')
    assert claude[claude.index('--tools') + 1] == ''
    codex = _command('codex', None, None, 'system', 'prompt', Path('/tmp/reply'), tools='')
    assert codex[codex.index('--sandbox') + 1] == 'read-only'


async def test_context_projection_and_include():
    task = dict(task_id='task', workspace_id='workspace', title='Failure', status='failed', phase='Failed', prompt='request', kind='workflow')
    step = dict(step_id='review', attempt=1, output={'error': 'bad'}, status='failed', run_id='run', agent_id='agent')
    store = SimpleNamespace(one=AsyncMock(return_value={'run_id': 'run', 'state': {}}), workspace_record=AsyncMock(return_value={'branch': 'repair'}), rows=AsyncMock(side_effect=[[step], [{'kind': 'user', 'thread_id': 'private', 'payload': {'text': 'SECRET'}}], [{'thread_id': 'private'}]]))
    context = await build_context(store, task, ['task', 'step', 'branch'])
    assert 'SECRET' not in context
    assert 'private_assessment' in context
    assert 'review' in context and 'repair' in context and 'Failure' in context
    assert len(context.encode()) <= 40000
    store.rows = AsyncMock(return_value=[step])
    context = await build_context(store, task, [])
    assert context == '[]'


async def test_missing_task_and_cli_errors():
    store = SimpleNamespace(one=AsyncMock(return_value=None))
    orch = SimpleNamespace(store=store)
    body = dict(task_id='missing', provider='claude', messages=[{'role': 'user', 'content': 'Why?'}])
    with unittest.TestCase().assertRaises(LookupError):
        await chat(orch, body)
    with unittest.TestCase().assertRaises(ValueError):
        await chat(orch, {**body, 'include': ['secret']})
    store.one.return_value = {'task_id': 'task'}
    with patch('orchestrator.investigate_assistant.build_context', AsyncMock(return_value='context')), patch('orchestrator.investigate_assistant._run', AsyncMock(side_effect=FileNotFoundError)):
        with unittest.TestCase().assertRaisesRegex(AssistantError, 'not installed'):
            await chat(orch, body)


class InvestigatorTests(unittest.IsolatedAsyncioTestCase):
    def test_findings(self):
        test_findings_last_block_and_invalid_block_are_hidden()

    def test_commands(self):
        test_commands_are_read_only()

    async def test_context(self):
        await test_context_projection_and_include()

    async def test_errors(self):
        await test_missing_task_and_cli_errors()


class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_error_statuses(self):
        import asyncio
        from orchestrator.api.assistant import assistant
        request = SimpleNamespace(json=AsyncMock(return_value=[]), app={'orch': object()})
        self.assertEqual((await assistant(request)).status, 400)
        request.json.return_value = {}
        for error, status in [(ValueError('bad messages'), 400), (LookupError('Task not found'), 404), (AssistantError('CLI timed out'), 502)]:
            with patch('orchestrator.api.assistant.chat', AsyncMock(side_effect=error)):
                self.assertEqual((await assistant(request)).status, status)
        orch = SimpleNamespace(store=SimpleNamespace(one=AsyncMock(return_value={'task_id': 'task'})))
        body = dict(task_id='task', provider='claude', messages=[{'role': 'user', 'content': 'Why?'}])
        with patch('orchestrator.investigate_assistant.build_context', AsyncMock(return_value='context')), patch('orchestrator.investigate_assistant._run', AsyncMock(side_effect=asyncio.TimeoutError)):
            with self.assertRaisesRegex(AssistantError, 'within'):
                await chat(orch, body)
