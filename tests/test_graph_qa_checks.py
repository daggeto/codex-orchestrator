"""QA passes own their conversations and permission evidence, including on Continue."""
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from orchestrator.recovery import WorkflowRecovery
from orchestrator.recovery_actions import recover_step
from orchestrator.roles.loader import RoleConfig, load_all_roles
from orchestrator.state.store import StateStore
from orchestrator.tasks import TaskService
from orchestrator.workflow_defs import WorkflowDefService
from orchestrator.workflows.engine import Workflow, WorkflowContext, continuation_checkpoint
from orchestrator.workflows.feature_graph import FEATURE_GRAPH
from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
from orchestrator.workflows.graph import GraphNodeStep
from orchestrator.workflows.qa_evidence import permission_retry_evidence
from orchestrator.workflows.steps import StepResult


def command(event_id, item_id, *, cmd='make test-python', cwd='/repo', restricted=True, exit_code=2):
    return {'id': event_id, 'kind': 'item/completed', 'payload': {'item': {
        'id': item_id, 'type': 'commandExecution', 'command': cmd, 'cwd': cwd,
        'exitCode': exit_code, 'aggregatedOutput': 'PermissionError: Operation not permitted' if restricted else 'passed'}}}


def approval(event_id=2, item_id='retry', cmd='make test-python', cwd='/repo'):
    return {'id': event_id, 'kind': 'item/autoApprovalReview/completed', 'payload': {
        'targetItemId': item_id, 'action': {'type': 'command', 'command': cmd, 'cwd': cwd},
        'review': {'status': 'approved'}}}


def checks_step(role='qa'):
    return GraphNodeStep('socket-checks', graph='custom',
        node={'profile': role, 'instructions': 'Run applicable checks.', 'fallback': None},
        allowed=['done', 'changes_requested', 'blocked'], table={}, upstream=[], relations=[])


class PermissionEvidenceTests(unittest.TestCase):
    def evidence(self, events):
        return permission_retry_evidence(events, '/repo')

    def test_persisting_restriction_has_readable_scoped_evidence(self):
        evidence = self.evidence([command(1, 'original'), approval(), command(3, 'retry')])
        self.assertTrue(evidence['verified'])
        self.assertEqual(evidence['commands'], [{'command': 'make test-python', 'cwd': '/repo',
            'original': 1, 'approval': 2, 'retry': 3, 'exit_code': 2}])

    def test_single_invocation_or_duplicate_notifications_do_not_prove_retry(self):
        original = command(1, 'original')
        for events in [[original], [original, original], [original, approval()]]:
            with self.subTest(events=events):
                self.assertFalse(self.evidence(events)['verified'])

    def test_wrong_command_cwd_item_or_approval_order_does_not_match(self):
        for request in [approval(cmd='make test'), approval(cwd='/other'),
                        approval(item_id='unrelated'), approval(event_id=0), approval(event_id=4)]:
            with self.subTest(request=request):
                self.assertFalse(self.evidence([command(1, 'original'), request, command(3, 'retry')])['verified'])

    def test_recovered_permission_failure_is_not_an_outstanding_blocker(self):
        self.assertFalse(self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0)])['verified'])

    def test_unrelated_failed_check_is_not_hidden_by_a_verified_retry(self):
        events = [command(1, 'original'), approval(), command(3, 'retry'),
                  command(4, 'another', cmd='make lint-css')]
        self.assertFalse(self.evidence(events)['verified'])

    def test_request_approval_is_also_supported_but_prose_is_not(self):
        request = {'id': 2, 'kind': 'item/commandExecution/requestApproval', 'payload': {
            'itemId': 'retry', 'command': 'make test-python', 'cwd': '/repo'}}
        self.assertTrue(self.evidence([command(1, 'original'), request, command(3, 'retry')])['verified'])
        prose = {'id': 2, 'kind': 'item/completed', 'payload': {'item': {
            'type': 'agentMessage', 'text': 'permissionRequest approved; retry failed'}}}
        self.assertFalse(self.evidence([command(1, 'original'), prose, command(3, 'retry')])['verified'])


class GraphQAChecksTests(unittest.IsolatedAsyncioTestCase):
    def context(self, status='done', events=None, role='qa'):
        text = '```orchestrator-result\n' + json.dumps({
            'status': status, 'summary': 'Sandbox permission restriction' if status == 'blocked' else 'Checks passed',
            'outputs': {}, 'findings': [], 'artifacts': {}, 'questions': [], 'next': None}) + '\n```'
        agent = SimpleNamespace(role=RoleConfig(name=role),
            send_message=AsyncMock(return_value=SimpleNamespace(ok=True, full_text=text, token_usage={})),
            start_thread=AsyncMock(side_effect=[SimpleNamespace(thread_id='pass-one'), SimpleNamespace(thread_id='pass-two')]),
            resume_thread=AsyncMock())
        store = SimpleNamespace(one=AsyncMock(return_value={'id': 40}), rows=AsyncMock(return_value=events or []))
        ctx = WorkflowContext(run_id='run', registry=None, store=store, bus=None,
                              variables={'task_id': 'task', 'cwd': '/repo'})
        ctx.get_agent_for_role = lambda role: agent
        ctx.persist = AsyncMock()
        ctx.persist_step_thread = AsyncMock()
        return ctx, agent

    async def test_old_graph_and_saved_thread_use_fresh_thread_ids_each_pass(self):
        ctx, agent = self.context()
        step = checks_step()
        ctx._threads['qa:codex:graph:socket-checks'] = 'old-pass'
        first = await step.execute(ctx)
        ctx.variables.update(first.output)
        second = await step.execute(ctx)
        self.assertTrue(first.success and second.success)
        self.assertEqual([call.args[0] for call in agent.send_message.await_args_list], ['pass-one', 'pass-two'])
        agent.resume_thread.assert_not_awaited()
        self.assertEqual(second.output['_graph_visits']['socket-checks'], 2)
        self.assertIn('Never cite earlier turns', agent.send_message.await_args.args[1])

    async def test_other_roles_keep_their_conversation(self):
        ctx, agent = self.context(role='reviewer')
        step = checks_step('reviewer')
        await step.execute(ctx)
        await step.execute(ctx)
        self.assertEqual(agent.start_thread.await_count, 1)
        ctx.store.one.assert_not_awaited()

    async def test_unverified_claim_stops_once_with_continue_and_current_pass_query(self):
        ctx, agent = self.context('blocked', [command(41, 'original')])
        result = await checks_step().execute(ctx)
        self.assertFalse(result.success)
        self.assertIn('QA did not attempt the permitted retry', result.error)
        self.assertIn('Continue', result.error)
        self.assertFalse(result.output['qa_permission_stop']['verified'])
        self.assertEqual(ctx.store.rows.await_args.args[1], ('task', 40, 'pass-one'))
        self.assertIn('thread_id IN', ctx.store.rows.await_args.args[0])
        self.assertEqual(agent.send_message.await_count, 1)
        service = SimpleNamespace(assess=AsyncMock())
        with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock()) as snapshot:
            stopped = await recover_step(service, ctx, Workflow(name='custom'), checks_step(), result)
        self.assertIs(stopped, result)
        snapshot.assert_not_awaited()
        self.assertEqual(service.assess.await_args.args[3]['executor'], 'src/orchestrator/workflows/graph.py')

    async def test_verified_claim_retains_event_ids(self):
        ctx, _ = self.context('blocked', [command(41, 'original'), approval(42), command(43, 'retry')])
        result = await checks_step().execute(ctx)
        self.assertTrue(result.output['qa_permission_stop']['verified'])
        self.assertEqual(result.output['qa_permission_stop']['evidence']['commands'][0]['retry'], 43)

    async def test_permission_recovery_is_deterministic_without_an_assessment_agent(self):
        for verified in (False, True):
            with self.subTest(verified=verified):
                ctx, _ = self.context('blocked', [command(41, 'original'), approval(42), command(43, 'retry')]
                                      if verified else [command(41, 'original')])
                failure = await checks_step().execute(ctx)
                store = SimpleNamespace(one=AsyncMock(return_value=None), write=AsyncMock())
                orch = SimpleNamespace(store=store, bus=SimpleNamespace(publish=AsyncMock()),
                                       registry=SimpleNamespace(create_agent=AsyncMock()))
                recovery = WorkflowRecovery(orch)
                result = await recovery.assess(ctx, 'socket-checks', failure.error,
                    {'qa_permission_stop': failure.output['qa_permission_stop']})
                self.assertEqual(result['decision'], 'input')
                self.assertIn('Continue', result['next_action'])
                self.assertNotIn('validation.py', result['summary'])
                if verified:
                    self.assertIn('make test-python', result['summary'])
                    self.assertIn('41 -> 42 -> 43', result['summary'])
                else:
                    self.assertIn('QA did not attempt', result['summary'])
                orch.registry.create_agent.assert_not_awaited()

    def test_continue_preserves_completed_work_and_retries_only_the_saved_step(self):
        workflow = Workflow(name='custom', steps=[checks_step()])
        saved = {'next_step': 'socket-checks', 'iteration': 8,
                 'variables': {'implementation': 'committed work', '_graph': {'implement': {'status': 'done'}}},
                 'threads': {'qa:codex:graph:socket-checks': 'old-pass'}}
        record = SimpleNamespace(status='failed', config={'workflow_signature': 'old-definition'},
                                 state={'checkpoint': deepcopy(saved)})
        self.assertEqual(continuation_checkpoint(workflow, record), {**saved, 'ux_policy_version': 0})


class QADefinitionAdoptionTests(unittest.IsolatedAsyncioTestCase):
    async def test_designed_seed_is_adopted_but_custom_checks_profiles_are_preserved(self):
        for profile in ('qa', 'custom-qa'):
            with self.subTest(profile=profile):
                data = deepcopy(FEATURE_DESIGNED_GRAPH)
                checks = next(node for node in data['nodes'] if node['id'] == 'checks')
                checks.pop('fresh_thread')
                checks['profile'] = profile
                checks['position'] = {'x': 17.0, 'y': 25.0}
                row = {'name': 'feature-designed', 'version': 3, 'definition': data}
                async def one(sql, params):
                    return row if params == ('feature-designed',) else None
                store = SimpleNamespace(one=AsyncMock(side_effect=one), write=AsyncMock())
                service = WorkflowDefService(SimpleNamespace(store=store, roles={}, workflows={}))
                service.check = lambda data: (None, [])
                service._revision = AsyncMock()
                service.reload = AsyncMock()
                await service.adopt_fresh_qa_checks()
                if profile == 'qa':
                    service._revision.assert_awaited_once()
                    self.assertTrue(checks['fresh_thread'])
                    self.assertEqual(checks['position'], {'x': 17.0, 'y': 25.0})
                else:
                    service._revision.assert_not_awaited()
                    self.assertNotIn('fresh_thread', checks)

    async def test_once_only_adoption_preserves_edits_and_revision_history(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(Path(directory) / 'state.db')
            await store.init()
            try:
                service = WorkflowDefService(SimpleNamespace(store=store, roles={}, workflows={}))
                service.check = lambda data: (None, [])
                service.reload = AsyncMock()
                original = {}
                for seed in (FEATURE_GRAPH, FEATURE_DESIGNED_GRAPH):
                    data = deepcopy(seed)
                    next(node for node in data['nodes'] if node['id'] == 'checks').pop('fresh_thread')
                    data['nodes'][0]['instructions'] = 'Custom instructions elsewhere'
                    if seed['name'] == 'feature-designed':
                        next(node for node in data['nodes'] if node['id'] == 'checks')['instructions'] = 'Custom checks'
                    original[seed['name']] = deepcopy(data)
                    await store.write('INSERT INTO workflow_defs (name,definition_json,version,created_at,updated_at) VALUES (?,?,1,?,?)',
                                      (seed['name'], json.dumps(data), 'now', 'now'))
                    await service._revision(seed['name'], 1, data)
                await service.adopt_fresh_qa_checks()
                await service.adopt_fresh_qa_checks()
                feature = await store.one('SELECT * FROM workflow_defs WHERE name=?', ('feature',))
                expected = original['feature']
                next(node for node in expected['nodes'] if node['id'] == 'checks')['fresh_thread'] = True
                self.assertEqual(feature['definition'], expected)
                self.assertEqual(feature['version'], 2)
                self.assertEqual(len(await service.revisions('feature')), 2)
                designed = await store.one('SELECT * FROM workflow_defs WHERE name=?', ('feature-designed',))
                self.assertEqual(designed['definition'], original['feature-designed'])
                self.assertEqual(designed['version'], 1)
            finally:
                await store.close()

    def test_both_feature_seeds_isolate_checks(self):
        for seed in (FEATURE_GRAPH, FEATURE_DESIGNED_GRAPH):
            self.assertTrue(next(node for node in seed['nodes'] if node['id'] == 'checks')['fresh_thread'])

    def test_new_role_snapshots_keep_retry_wording_without_widening_network(self):
        roles = load_all_roles(Path(__file__).resolve().parents[1] / 'roles')
        service = TaskService.__new__(TaskService)
        service.orch = SimpleNamespace(roles=roles, config=SimpleNamespace(default_model='default'))
        snapshot = service.role({'role': 'qa'})
        self.assertEqual(snapshot, asdict(roles['qa']))
        self.assertEqual(snapshot['sandbox'], 'workspace-write')
        self.assertIn('Never cite earlier turns', snapshot['system_prompt'])
        for role in roles.values():
            self.assertFalse(any('network' in key for key in role.config_overrides))
