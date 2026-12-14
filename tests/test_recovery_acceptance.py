"""Recovery reservations retain accepted revisions and never replay stopped mutations."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from orchestrator.api.recovery import accept
from orchestrator.recovery import WorkflowRecovery, incident_view, recovery_context, retry_block
from orchestrator.tasks import Conflict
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

        store = SimpleNamespace(one=AsyncMock(side_effect=[incident, None, {'run_id': 'run'}, {'status': 'active', 'leased': 0}]),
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


class RecoveryPresentationTests(unittest.IsolatedAsyncioTestCase):
    run_record = RecoveryAcceptanceTests.run_record
    task = RecoveryAcceptanceTests.task

    def context(self):
        run = self.run_record()
        definition = Workflow('example', steps=[AssignStep('implement', role='implementer', message_template='Fix')])
        return dict(latest={'run_id': 'run'}, run=run, definition=definition,
                    checkpoint={'iteration': 1, 'variables': {}}, checkpoint_error=None,
                    workspace={'status': 'active', 'leased': 0}, owner_alive=False)

    async def test_checkpoint_is_not_computed_for_nonretryable_task_or_run(self):
        for task_status, run_status, kind, archived in (
            ('completed', 'completed', 'workflow', None),
            ('completed', 'failed', 'workflow', None),
            ('active', 'failed', 'workflow', None),
            ('queued', 'paused', 'workflow', None),
            ('cancelled', 'interrupted', 'workflow', None),
            ('failed', 'active', 'workflow', None),
            ('failed', 'failed', 'agent', None),
            ('failed', 'failed', 'workflow', 'now'),
        ):
            with self.subTest(task_status=task_status, run_status=run_status, kind=kind, archived=archived):
                task, run = self.task(), self.run_record()
                task.update(status=task_status, kind=kind, archived_at=archived)
                run.status = run_status
                orch = SimpleNamespace(store=SimpleNamespace(
                    one=AsyncMock(side_effect=[{'run_id': 'run'}, {'status': 'active', 'leased': 0}]),
                    get_workflow_run=AsyncMock(return_value=run)), workflows={'example': self.context()['definition']})
                with patch('orchestrator.workflows.engine.continuation_checkpoint') as checkpoint:
                    ctx = await recovery_context(orch, task)
                    checkpoint.assert_not_called()
                self.assertIsNone(ctx['checkpoint'])

    async def test_malformed_stopped_checkpoint_becomes_a_shared_refusal(self):
        for error in (ValueError('No reliable checkpoint'), KeyError('requirement'), AttributeError('checkpoint variables'), TypeError('checkpoint data')):
            with self.subTest(error=type(error).__name__):
                task, run = self.task(), self.run_record()
                orch = SimpleNamespace(store=SimpleNamespace(
                    one=AsyncMock(side_effect=[{'run_id': 'run'}, {'status': 'active', 'leased': 0}]),
                    get_workflow_run=AsyncMock(return_value=run)), workflows={'example': self.context()['definition']},
                    tasks=SimpleNamespace(running={}, cancelling={}))
                with patch('orchestrator.workflows.engine.continuation_checkpoint', side_effect=error):
                    ctx = await recovery_context(orch, task)
                incident = dict(run_id='run', status='needs_input')
                reason = retry_block(orch, task, ctx, incident)
                self.assertIsNotNone(reason)
                self.assertEqual(incident_view(orch, task, ctx, incident)['retry_blocked_reason'], reason)
                self.assertFalse(incident_view(orch, task, ctx, incident)['retry_eligible'])

    async def test_empty_history_does_not_compute_recovery_context(self):
        orch = SimpleNamespace(store=SimpleNamespace(task=AsyncMock(return_value=self.task()), rows=AsyncMock(return_value=[])))
        with patch('orchestrator.recovery.recovery_context', AsyncMock()) as context:
            self.assertEqual(await WorkflowRecovery(orch).history(task_id='task'), [])
            context.assert_not_awaited()

    async def test_an_accepted_request_is_reconciled_before_current_eligibility(self):
        incident = dict(incident_id='incident', operation_id=None, run_id='run', status='superseded')
        prior = dict(incident_id='incident', task_id='task')
        store = SimpleNamespace(one=AsyncMock(side_effect=[incident, prior]))
        orch = SimpleNamespace(store=store, tasks=SimpleNamespace(accept_lock=asyncio.Lock()))
        request = SimpleNamespace(app={'orch': orch}, match_info={'task_id': 'task', 'incident_id': 'incident'},
                                  json=AsyncMock(return_value={'request_id': 'saved-request'}))
        with patch('orchestrator.api.recovery.recovery_context', AsyncMock()) as context:
            self.assertEqual((await accept(request)).status, 202)
            context.assert_not_awaited()

    async def test_every_refusal_is_shared_by_presentation_and_acceptance(self):
        cases = [
            ('Incident no longer needs input', 'incident', 'status', 'recovered'),
            ('Restore this task before retrying recovery', 'task', 'archived_at', 'now'),
            ('Recovery retry is only available for workflow tasks', 'task', 'kind', 'agent'),
            ('Task is not stopped for recovery', 'task', 'status', 'completed'),
            ('Task is running or cancelling', 'running', 'task', True),
            ('Task is running or cancelling', 'cancelling', 'task', True),
            ('Task belongs to another live service', 'ctx', 'owner_alive', True),
            ('Incident belongs to an older workflow run', 'incident', 'run_id', 'old'),
            ('Unknown workflow: example. Start a new task with an available workflow.', 'ctx', 'definition', None),
            ('Workflow is no longer stopped', 'run', 'status', 'completed'),
            ('Saved checkpoint cannot be read', 'ctx', 'checkpoint_error', 'Saved checkpoint cannot be read'),
            ('The workflow step budget needs explicit extension through Continue', 'checkpoint', 'iteration', 100000),
            ('Resolve the pending user decision before retrying recovery', 'task', 'status', 'waiting_input'),
            ('Workspace is not active', 'workspace', 'status', 'archived'),
            ('Workspace is in use by another operation', 'workspace', 'leased', 1),
            ('Workspace is not active', 'ctx', 'workspace', None),
        ]
        for reason, target, key, value in cases:
            with self.subTest(reason=reason, target=target):
                task, ctx = self.task(), self.context()
                incident = dict(incident_id='incident', operation_id=None, run_id='run', status='needs_input', result={})
                tasks = SimpleNamespace(running={}, cancelling={}, accept_lock=asyncio.Lock())
                orch = SimpleNamespace(tasks=tasks, store=SimpleNamespace(
                    one=AsyncMock(side_effect=[incident, None]), task=AsyncMock(return_value=task)))
                targets = dict(task=task, incident=incident, ctx=ctx, checkpoint=ctx['checkpoint'],
                               workspace=ctx['workspace'], running=tasks.running, cancelling=tasks.cancelling)
                if target == 'run':
                    setattr(ctx['run'], key, value)
                else:
                    targets[target][key] = value
                self.assertEqual(retry_block(orch, task, ctx, incident), reason)
                self.assertEqual(incident_view(orch, task, ctx, incident)['retry_blocked_reason'], reason)
                request = SimpleNamespace(app={'orch': orch}, match_info={'task_id': 'task', 'incident_id': 'incident'},
                                          json=AsyncMock(return_value={'request_id': 'retry'}))
                with patch('orchestrator.api.recovery.recovery_context', AsyncMock(return_value=ctx)):
                    with self.assertRaises(Conflict) as raised:
                        await accept(request)
                self.assertEqual(str(raised.exception), reason)

    async def test_history_classifies_without_rewriting_saved_incidents(self):
        for status in ('completed', 'failed', 'interrupted', 'waiting_input'):
            with self.subTest(status=status):
                task, ctx = self.task(), self.context()
                task['status'] = status
                ctx['run'].status = 'completed' if status == 'completed' else 'failed'
                if status == 'waiting_input':
                    ctx['run'].state['phase'] = 'waiting_for_plan_approval'
                incidents = [dict(incident_id=i, run_id='run', status='needs_input', result={}) for i in ('plan-approval', 'architect')]
                store = SimpleNamespace(task=AsyncMock(return_value=task), rows=AsyncMock(side_effect=[incidents, [], []]))
                orch = SimpleNamespace(store=store, tasks=SimpleNamespace(running={}, cancelling={}))
                with patch('orchestrator.recovery.recovery_context', AsyncMock(return_value=ctx)):
                    history = await WorkflowRecovery(orch).history(task_id='task')
                for incident in history:
                    self.assertEqual(incident['status'], 'needs_input')
                    self.assertEqual(incident['current'], status != 'completed')
                    self.assertEqual(incident['retry_eligible'], status != 'completed')
                self.assertEqual(store.rows.await_count, 3)

    def test_no_run_and_archived_classification(self):
        task, ctx = self.task(), self.context()
        orch = SimpleNamespace(tasks=SimpleNamespace(running={}, cancelling={}))
        incident = dict(run_id=None, status='needs_input')
        ctx.update(latest=None, run=None, definition=None, checkpoint=None)
        self.assertTrue(incident_view(orch, task, ctx, incident)['current'])
        self.assertIsNone(retry_block(orch, task, ctx, incident))
        task['archived_at'] = 'now'
        self.assertFalse(incident_view(orch, task, ctx, incident)['current'])
