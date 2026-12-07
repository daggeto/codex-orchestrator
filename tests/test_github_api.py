"""GitHub pull request listing, brief prompts and brief-label handling."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from orchestrator import github
from orchestrator.api import github as github_api
from orchestrator.api import tasks as tasks_api
from orchestrator.state.store import StateStore
from orchestrator.tasks import brief_variables


def row(**extra):
    return {'number': 7, 'title': 'Idea', 'url': 'https://github.com/o/r/pull/7', 'headRefName': 'idea',
            'baseRefName': 'main', 'headRefOid': 'abc', 'isDraft': False, 'labels': [{'name': 'brief'}],
            'reviewDecision': 'REVIEW_REQUIRED', 'mergeable': 'MERGEABLE', 'author': {'login': 'me'},
            'statusCheckRollup': [], 'isCrossRepository': False, **extra}


class NormalizeTests(unittest.TestCase):
    def test_checks_brief_and_vercel(self):
        pull = github.normalize(row(statusCheckRollup=[
            {'context': 'Vercel', 'state': 'SUCCESS', 'targetUrl': 'https://vercel.com/o/r/1'},
            {'name': 'tests', 'status': 'COMPLETED', 'conclusion': 'FAILURE'},
            {'name': 'lint', 'status': 'IN_PROGRESS', 'conclusion': None}]))
        self.assertTrue(pull['brief'])
        self.assertEqual({'state': 'failure', 'passed': 1, 'failed': 1, 'pending': 1}, pull['checks'])
        self.assertEqual('https://vercel.com/o/r/1', pull['vercel']['inspect_url'])
        self.assertEqual('review_required', pull['review'])

    def test_no_checks(self):
        pull = github.normalize(row(labels=[]))
        self.assertFalse(pull['brief'])
        self.assertEqual('none', pull['checks']['state'])
        self.assertIsNone(pull['vercel'])


class BriefVariablesTests(unittest.TestCase):
    def test_markdown_files_are_appended(self):
        with tempfile.TemporaryDirectory() as root:
            Path(root, 'docs').mkdir()
            Path(root, 'docs/idea.md').write_text('Build the thing')
            result = brief_variables('Plan it', {'brief': True, 'files': ['docs/idea.md', '../escape.md'], 'body': 'Body',
                                                 'url': 'u', 'number': 7}, root)
        self.assertIn('### docs/idea.md\n\nBuild the thing', result['task_description'])
        self.assertNotIn('Body', result['task_description'])
        self.assertEqual('u', result['source_pr_url'])

    def test_pr_body_is_the_fallback(self):
        with tempfile.TemporaryDirectory() as root:
            result = brief_variables('Plan it', {'brief': True, 'files': [], 'body': 'Body text'}, root)
        self.assertIn('### Pull request description\n\nBody text', result['task_description'])

    def test_non_brief_source_keeps_prompt(self):
        self.assertNotIn('task_description', brief_variables('Plan it', {'brief': False, 'url': 'u'}, '/tmp'))


class PullRequestApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = StateStore(Path(self.temp.name) / 'state.db')
        self.addAsyncCleanup(self.store.close)
        await self.store.init()
        main = self.temp.name
        await self.store.write("INSERT INTO repositories VALUES ('repo','Repo',?,?,1,'now','now')", (main, main + '/.git'))
        await self.store.write("INSERT INTO workspaces VALUES ('main','repo','main',?,'main','sha','active','now','now')", (main,))
        await self.store.write("INSERT INTO workspaces VALUES ('wt','repo','worktree','/wt/idea','idea','sha','active','now','now')")
        await self.store.write("INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,status,phase,settings_json,fingerprint,created_at,updated_at) VALUES ('t1','wt','Task','Prompt','workflow','active','Phase','{}','fp','now','now')")
        app = web.Application(middlewares=[tasks_api.errors])
        app['orch'] = SimpleNamespace(store=self.store)
        github_api.register(app)
        self.client = TestClient(TestServer(app))
        self.addAsyncCleanup(self.client.close)
        await self.client.start_server()

    async def test_lists_and_filters_by_branch_with_links(self):
        listing = {'available': True, 'pull_requests': [github.normalize(row()), github.normalize(row(number=8, headRefName='other'))]}
        with mock.patch.object(github, 'list_pull_requests', mock.AsyncMock(return_value=listing)):
            result = await (await self.client.get('/api/repositories/repo/pull-requests?branch=idea')).json()
        self.assertEqual([7], [pull['number'] for pull in result['pull_requests']])
        self.assertEqual(('wt', 't1'), (result['pull_requests'][0]['workspace_id'], result['pull_requests'][0]['task_id']))

    async def test_unavailable_github_is_reported_not_raised(self):
        with mock.patch.object(github, 'github_slug', mock.AsyncMock(side_effect=github.Unavailable('Install gh'))):
            result = await (await self.client.get('/api/repositories/repo/pull-requests?refresh=1')).json()
        self.assertEqual({'available': False, 'reason': 'Install gh', 'pull_requests': []}, result)

    async def test_label_removal_is_recorded_once(self):
        with mock.patch.object(github, 'remove_label', mock.AsyncMock()) as remove:
            orch = SimpleNamespace(store=self.store)
            await tasks_api.clear_brief_label(orch, 't1', self.temp.name, 7)
            await tasks_api.clear_brief_label(orch, 't1', self.temp.name, 7)
        remove.assert_awaited_once()
        events = await self.store.rows("SELECT kind,payload_json FROM task_events WHERE task_id='t1'")
        self.assertEqual(['github.label_removed'], [event['kind'] for event in events])
        self.assertEqual(7, events[0]['payload']['number'])


if __name__ == '__main__':
    unittest.main()
