"""Replacing the task behind a mission step: link another task, or start the step over."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from orchestrator.missions import MissionService, _key
from orchestrator.state.store import StateStore
from orchestrator.tasks import Conflict

PLAN = {
    'brief': {'title': 'Phase 4', 'out_of_scope': []},
    'items': [
        {'id': 'grid', 'kind': 'workflow', 'title': 'Grid', 'prompt': 'Build the grid', 'depends_on': [],
         'workflow': 'small-change', 'temp_workflow': None, 'lanes': None, 'roles': None},
        {'id': 'run', 'kind': 'workflow', 'title': 'Run', 'prompt': 'Run the grid', 'depends_on': ['grid'],
         'workflow': 'small-change', 'temp_workflow': None, 'lanes': None, 'roles': None},
    ],
}


class MissionReplaceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / 'state.db')
        await self.store.init()
        for repo in ('repo', 'other'):
            await self.store.write('INSERT INTO repositories VALUES (?,?,?,?,1,?,?)', (repo, repo, f'/{repo}', f'/{repo}/.git', 'now', 'now'))
        await self.store.write("INSERT INTO workspaces VALUES ('main','repo','main','/repo','main','sha','active','now','now')")
        await self.store.write("INSERT INTO workspaces VALUES ('elsewhere','other','main','/other','main','sha','active','now','now')")
        await self.task('failed', 'failed')
        await self.store.write("INSERT INTO missions (mission_id,workspace_id,title,brief_json,plan_json,status,idempotency_key,created_at,updated_at) "
                               "VALUES ('m','main','Phase 4','{}',?,'active',NULL,'now','now')", (json.dumps(PLAN),))
        await self.store.write("INSERT INTO mission_items VALUES ('m','grid','failed','workflow','Grid','[]','blocked','{}',0,'now')")
        await self.store.write("INSERT INTO mission_items VALUES ('m','run',NULL,'workflow','Run','[\"grid\"]','waiting','{}',1,'now')")
        self.orch = Mock()
        self.orch.store = self.store
        self.submitted = []

        async def submit(workspace_id, prompt, kind, settings, isolation, idempotency_key):
            self.submitted.append(idempotency_key)
            return await self.task(f'fresh-{len(self.submitted)}', 'queued', settings)
        self.orch.tasks.submit = AsyncMock(side_effect=submit)
        self.missions = MissionService(self.orch)

    async def asyncTearDown(self):
        await self.store.close()
        self.temp.cleanup()

    async def task(self, task_id, status, settings=None, workspace='main'):
        await self.store.write(
            'INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,status,phase,settings_json,fingerprint,created_at,updated_at) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (task_id, workspace, task_id, 'prompt', 'workflow', status, status, json.dumps(settings or {}), task_id, task_id, task_id))
        return await self.store.task(task_id)

    def item(self, mission, item_id):
        return next(item for item in mission['items'] if item['item_id'] == item_id)

    async def test_split_off_task_is_offered_first_and_linking_it_unblocks_the_step(self):
        await self.task('unrelated', 'active')
        await self.task('successor', 'active', {'scope_origin': {'task_id': 'failed'}})
        candidates = await self.missions.candidates('m', 'grid')
        self.assertEqual(['successor', 'unrelated'], [task['task_id'] for task in candidates])
        self.assertTrue(candidates[0]['from_item'])
        mission = await self.missions.replace('m', 'grid', 'successor')
        grid = self.item(mission, 'grid')
        self.assertEqual(('running', 'successor'), (grid['status'], grid['task_id']))
        self.assertEqual(['failed'], [entry['task_id'] for entry in grid['replaced']])
        self.assertEqual('grid', (await self.store.task('successor'))['settings']['mission']['item'])
        await self.store.write("UPDATE tasks SET status='completed' WHERE task_id='successor'")
        self.assertEqual('ready', self.item(await self.missions.get('m'), 'run')['status'])

    async def test_start_over_submits_with_a_new_idempotency_key(self):
        mission = await self.missions.replace('m', 'grid', None)
        grid = self.item(mission, 'grid')
        self.assertEqual(('running', 'fresh-1'), (grid['status'], grid['task_id']))
        await self.store.write("UPDATE tasks SET status='failed' WHERE task_id='fresh-1'")
        await self.missions.replace('m', 'grid', None)
        self.assertEqual(2, len(set(self.submitted)))
        self.assertNotIn(_key('m', 'grid'), self.submitted)

    async def test_refuses_tasks_from_other_repositories_or_other_steps_and_done_steps(self):
        await self.task('foreign', 'active', workspace='elsewhere')
        with self.assertRaisesRegex(ValueError, 'another repository'):
            await self.missions.replace('m', 'grid', 'foreign')
        await self.store.write("UPDATE mission_items SET task_id='failed' WHERE item_id='run'")
        await self.task('spare', 'completed')
        await self.store.write("UPDATE mission_items SET task_id='spare' WHERE item_id='grid'")
        with self.assertRaisesRegex(Conflict, 'done'):
            await self.missions.replace('m', 'grid', None)
        with self.assertRaisesRegex(Conflict, 'already runs'):
            await self.missions.replace('m', 'run', 'spare')

    async def test_replan_restarts_blocked_steps_from_the_new_plan_and_keeps_done_ones(self):
        revised = json.loads(json.dumps(PLAN))
        revised['brief']['title'] = 'Phase 4b'
        revised['items'][0]['prompt'] = 'Build the grid with the new requirements'
        revised['items'].append({'id': 'docs', 'kind': 'workflow', 'title': 'Docs', 'prompt': 'Document it', 'depends_on': [],
                                 'workflow': 'small-change', 'temp_workflow': None, 'lanes': None, 'roles': None})
        with patch('orchestrator.workflows.task_plan.validate_plan', AsyncMock(return_value=(revised, []))):
            mission = await self.missions.replan('m', revised)
        grid = self.item(mission, 'grid')
        self.assertEqual(('Phase 4b', 'running', 'fresh-1'), (mission['title'], grid['status'], grid['task_id']))
        self.assertEqual(['failed'], [entry['task_id'] for entry in grid['replaced']])
        self.assertEqual('running', self.item(mission, 'docs')['status'])
        self.assertEqual('waiting', self.item(mission, 'run')['status'])
        self.assertIn('new requirements', self.orch.tasks.submit.await_args_list[0].args[1])
        self.assertNotIn(_key('m', 'grid'), self.submitted)
        # A running step cannot be dropped, and a running step that stays keeps its task.
        revised['items'] = revised['items'][1:]
        revised['items'][0]['depends_on'] = []
        with patch('orchestrator.workflows.task_plan.validate_plan', AsyncMock(return_value=(revised, []))):
            with self.assertRaisesRegex(Conflict, 'Still running: Grid'):
                await self.missions.replan('m', revised)

    async def test_replan_keeps_each_interview_chat_with_the_mission(self):
        self.assertEqual([], (await self.missions.get('m'))['interview'])
        chat = [{'role': 'user', 'content': 'Score my singing against the vocal stem'},
                {'role': 'assistant', 'content': 'Failed', 'error': True},
                {'role': 'assistant', 'content': 'Plan: f0 job first'},
                {'role': 'system', 'content': 'ignored'}, 'junk']
        with patch('orchestrator.workflows.task_plan.validate_plan', AsyncMock(return_value=(PLAN, []))):
            mission = await self.missions.replan('m', PLAN, chat)
            mission = await self.missions.replan('m', PLAN, [])
        self.assertEqual(1, len(mission['interview']))
        session = mission['interview'][0]
        self.assertEqual('replan', session['kind'])
        self.assertEqual([('user', 'Score my singing against the vocal stem'), ('assistant', 'Plan: f0 job first')],
                         [(m['role'], m['content']) for m in session['messages']])
        with patch('orchestrator.workflows.task_plan.validate_plan', AsyncMock(return_value=(PLAN, []))):
            with self.assertRaisesRegex(ValueError, 'interview must be a list'):
                await self.missions.replan('m', PLAN, 'not a list')


if __name__ == '__main__':
    unittest.main()
