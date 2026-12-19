"""Replacing the task behind a mission step: link another task, or start the step over."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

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
        await self.store.write("INSERT INTO missions VALUES ('m','main','Phase 4','{}',?,'active',NULL,'now','now')", (json.dumps(PLAN),))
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


if __name__ == '__main__':
    unittest.main()
