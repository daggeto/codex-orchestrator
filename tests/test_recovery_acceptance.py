"""Recovery reservations retain accepted revisions and never replay stopped mutations."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from orchestrator.api.recovery import accept
from orchestrator.recovery import WorkflowRecovery
from orchestrator.state.store import WorkflowRunRecord
from orchestrator.workflows.engine import Workflow
from orchestrator.workflows.steps import AssignStep


class RecoveryAcceptanceTests(unittest.IsolatedAsyncioTestCase):
    def run_record(self):
        return WorkflowRunRecord('run', 'example', status='failed', updated_at='old-revision', state={
            'checkpoint': {'next_step': 'implement', 'iteration': 1, 'variables': {}}})

    def task(self):
        return {'task_id': 'task', 'workspace_id': 'workspace', 'kind': 'workflow',
                'status': 'failed', 'archived_at': None, 'owner_pid': None,
                'owner_started': None, 'updated_at': 'task-revision'}

    async def test_explicit_retry_schedules_the_exact_accepted_revision(self):
        run = self.run_record()
        incident = {'incident_id': 'incident', 'operation_id': None, 'run_id': 'run',
                    'status': 'needs_input', 'result': {}}
        db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(rowcount=1)))

        @asynccontextmanager
        async def transaction():
            yield db

        store = SimpleNamespace(one=AsyncMock(side_effect=[incident, None, {'run_id': 'run'}]),
            task=AsyncMock(return_value=self.task()), get_workflow_run=AsyncMock(return_value=run),
            transaction=transaction)
        tasks = SimpleNamespace(accept_lock=asyncio.Lock(), running={}, cancelling={}, owner_pid=1,
                                execute=Mock(return_value='reserved-job'), schedule=Mock())
        orch = SimpleNamespace(store=store, tasks=tasks, workflows={
            'example': Workflow('example', steps=[AssignStep('implement', role='implementer', message_template='Fix')])})
        request = SimpleNamespace(app={'orch': orch}, match_info={'task_id': 'task', 'incident_id': 'incident'},
                                  json=AsyncMock(return_value={'request_id': 'retry-1'}))
        response = await accept(request)
        self.assertEqual(response.status, 202)
        run_write = next(call for call in db.execute.await_args_list if 'UPDATE workflow_runs' in call.args[0])
        accepted_revision = run_write.args[1][1]
        scheduled = tasks.execute.call_args.kwargs['continuation']
        self.assertEqual(scheduled.updated_at, accepted_revision)
        self.assertEqual(scheduled.status, 'accepted')
        self.assertEqual(scheduled.state['checkpoint']['variables']['_assistant_retry_request'], 'retry-1')
        self.assertEqual(tasks.execute.call_args.kwargs['assistance_only'], 'recover')
        self.assertEqual(run_write.args[1][-2:], ('old-revision', 'failed'))

    async def test_startup_reserves_before_scheduling_assistance(self):
        for reserved in (False, True):
            with self.subTest(reserved=reserved):
                run = self.run_record()
                store = SimpleNamespace(rows=AsyncMock(side_effect=[[], [{'task_id': 'task'}]]),
                    task=AsyncMock(return_value=self.task()),
                    workspace_record=AsyncMock(return_value={'workspace_id': 'workspace', 'status': 'active'}),
                    one=AsyncMock(side_effect=[None, {'run_id': 'run'}, None]),
                    get_workflow_run=AsyncMock(return_value=run),
                    claim_workflow_continuation=AsyncMock(return_value=reserved))
                completed = asyncio.get_running_loop().create_future()
                completed.set_result(None)
                tasks = SimpleNamespace(accept_lock=asyncio.Lock(), running={}, owner_pid=1,
                    execute=Mock(return_value='assessment-job'), schedule=Mock(return_value=completed))
                orch = SimpleNamespace(store=store, tasks=tasks, workflows={
                    'example': Workflow('example', steps=[AssignStep('implement', role='implementer', message_template='Fix')])})
                await WorkflowRecovery(orch)._recover_existing()
                store.claim_workflow_continuation.assert_awaited_once_with(run, expected_task_revision='task-revision')
                if reserved:
                    self.assertEqual(run.status, 'accepted')
                    self.assertEqual(tasks.execute.call_args.kwargs['assistance_only'], 'recover')
                else:
                    tasks.schedule.assert_not_called()


class RecoveryReservationStoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_startup_claim_is_atomic_with_task_revision_and_status(self):
        from pathlib import Path
        import tempfile
        from orchestrator.state.store import StateStore
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        store = StateStore(root / 'state.db')
        await store.init()
        self.addAsyncCleanup(store.close)
        await store.write("INSERT INTO repositories VALUES ('repo','Repo',?,'git',1,'now','now')", (str(root),))
        await store.write("INSERT INTO workspaces VALUES ('workspace','repo','worktree',?,'feature','sha','active','now','now')", (str(root),))
        await store.write("INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,settings_json,status,fingerprint,created_at,updated_at) VALUES ('task','workspace','Work','Work','workflow','{}','failed','','now','task-revision')")
        await store.save_workflow_run(WorkflowRunRecord('run', 'example', status='interrupted'))
        await store.write("UPDATE workflow_runs SET task_id='task' WHERE run_id='run'")
        original = await store.get_workflow_run('run')
        for status, revision in (('cancelled', 'task-revision'), ('failed', 'newer-revision')):
            with self.subTest(status=status, revision=revision):
                await store.write("UPDATE tasks SET status=?,updated_at=? WHERE task_id='task'", (status, revision))
                run = await store.get_workflow_run('run')
                self.assertFalse(await store.claim_workflow_continuation(run, expected_task_revision='task-revision'))
                saved = await store.get_workflow_run('run')
                self.assertEqual(saved.status, 'interrupted')
                self.assertEqual(saved.updated_at, original.updated_at)
        await store.write("UPDATE tasks SET status='failed',updated_at='task-revision' WHERE task_id='task'")
        run = await store.get_workflow_run('run')
        self.assertTrue(await store.claim_workflow_continuation(run, expected_task_revision='task-revision'))
        saved = await store.get_workflow_run('run')
        self.assertEqual(run.updated_at, saved.updated_at)
        self.assertEqual(saved.status, 'accepted')
        self.assertEqual((await store.task('task'))['status'], 'queued')
