"""QA passes own their conversations and permission evidence, including on Continue."""
from copy import deepcopy
from dataclasses import asdict
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from orchestrator.agents.base import ThreadInfo
from orchestrator.agents.codex import CodexAgent
from orchestrator.protocol.events import StreamEvent
from orchestrator.protocol.jsonrpc import JSONRPCRequest
from orchestrator.recovery import WorkflowRecovery
from orchestrator.recovery_actions import recover_step
from orchestrator.roles.loader import RoleConfig, load_all_roles
from orchestrator.state.store import AgentRecord, StateStore
from orchestrator.tasks import TaskService
from orchestrator.workflow_defs import WorkflowDefService
from orchestrator.workflows.engine import Workflow, WorkflowContext, continuation_checkpoint
from orchestrator.workflows.feature_graph import FEATURE_GRAPH
from orchestrator.workflows.feature_designed import FEATURE_DESIGNED_GRAPH
from orchestrator.workflows.graph import GraphNodeStep
from orchestrator.workflows.qa_evidence import active_permission_claim, permission_retry_evidence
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
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0)])
        self.assertFalse(evidence['verified'])
        self.assertEqual(evidence['outstanding_commands'], [])
        self.assertEqual(evidence['recovered_commands'][0]['retry'], 3)

    def test_success_without_matching_scoped_approval_does_not_clear_a_restriction(self):
        for request in [approval(cmd='make test'), approval(cwd='/other'),
                        approval(item_id='unrelated'), approval(event_id=4)]:
            with self.subTest(request=request):
                evidence = self.evidence([command(1, 'original'), request,
                    command(3, 'retry', restricted=False, exit_code=0)])
                self.assertEqual(evidence['recovered_commands'], [])
                self.assertEqual([item['item_id'] for item in evidence['outstanding_commands']], ['original'])

    def test_recovered_command_does_not_hide_another_persisting_restriction(self):
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0),
            command(4, 'lint-original', cmd='make lint-css'),
            approval(5, 'lint-retry', cmd='make lint-css'),
            command(6, 'lint-retry', cmd='make lint-css')])
        self.assertTrue(evidence['verified'])
        self.assertEqual(evidence['commands'][0]['command'], 'make lint-css')
        self.assertEqual(evidence['recovered_commands'][0]['command'], 'make test-python')

    def test_later_restriction_after_a_recovered_command_stays_outstanding(self):
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0), command(4, 'later')])
        self.assertFalse(evidence['verified'])
        self.assertEqual([item['item_id'] for item in evidence['outstanding_commands']], ['later'])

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

    def test_active_claim_ignores_recovered_command_history_only(self):
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0)])
        history = ('make test-python (cwd /repo) failed with '
                   'PermissionError: Operation not permitted; approved retry passed')
        report = {'summary': 'Missing executable: eslint', 'outputs': {'commands': history},
                  'findings': [{'severity': 'note', 'text': history}],
                  'artifacts': {'commands': ['make test-python']}}
        self.assertFalse(active_permission_claim(report, evidence))
        self.assertTrue(active_permission_claim(report, self.evidence([])))
        for history_only in ({'artifacts': {'notes': history}},
                             {'outputs': {'permission_retry_evidence': history}}):
            with self.subTest(history_only=history_only):
                self.assertFalse(active_permission_claim({**report, **history_only}, evidence))
        for active in ({'summary': 'Socket binds blocked by the sandbox'},
                       {'outputs': {'not_run': 'make test-python: operation not permitted'}},
                       {'questions': ['May QA request sandbox permission for socket binds?']},
                       {'findings': [{'severity': 'blocker', 'text': 'PermissionError persisted'}]}):
            with self.subTest(active=active):
                self.assertTrue(active_permission_claim({**report, **active}, evidence))

    def test_recovered_events_do_not_clear_unmatched_or_unresolved_history(self):
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0)])
        for text in ('make lint-css (cwd /repo): sandbox denied; approved retry passed',
                     'make test-python (cwd /other): sandbox denied; approved retry passed',
                     'make test-python (cwd /repo-other): sandbox denied; approved retry passed',
                     'make test-python-extra (cwd /repo): sandbox denied; approved retry passed',
                     'make test-python (cwd /repo): sandbox denied; approval unavailable',
                     'make test-python (cwd /repo): sandbox denied; approved retry passed; '
                     'make lint-css: sandbox denied; approval unavailable',
                     'make test-python (cwd /repo): sandbox denied; approved retry passed. '
                     'make lint-css: sandbox denied; approval unavailable'):
            with self.subTest(text=text):
                self.assertTrue(active_permission_claim({'outputs': {'commands': text}}, evidence))

    def test_history_recovery_requires_a_complete_exact_entry(self):
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0)])
        entry = ('make test-python (cwd /repo) failed with '
                 'PermissionError: Operation not permitted; approved retry passed')
        self.assertFalse(active_permission_claim({'outputs': {'commands': entry}}, evidence))
        for text in (entry.replace('make test-python', 'make test-python -k sockets'),
                     entry.replace('/repo', '/repo -k sockets'),
                     entry.replace('; approved retry', '; make lint-css: sandbox denied; approved retry'),
                     entry.replace('; approved retry', ' and make lint-css: sandbox denied; approved retry'),
                     entry.replace('PermissionError:', 'PermissionError: new restriction:'),
                     entry.replace('(cwd /repo)', '(cwd /repo, item unrelated)'),
                     entry + '\nmake lint-css: sandbox denied; approval unavailable'):
            with self.subTest(text=text):
                self.assertTrue(active_permission_claim({'outputs': {'commands': text}}, evidence))

    def test_history_can_match_saved_commands_with_arguments(self):
        cmd = 'make test-python -k sockets'
        evidence = self.evidence([command(1, 'original', cmd=cmd), approval(cmd=cmd),
            command(3, 'retry', cmd=cmd, restricted=False, exit_code=0)])
        entry = (cmd + ' (cwd /repo) failed with '
                 'PermissionError: Operation not permitted; approved retry passed')
        self.assertFalse(active_permission_claim({'outputs': {'commands': entry}}, evidence))

    def test_labelled_recovery_preserves_unmatched_claims(self):
        evidence = self.evidence([command(1, 'original'), approval(),
            command(3, 'retry', restricted=False, exit_code=0)])
        entry = ('Command: make test-python\ncwd: /repo\nOriginal item: original\n'
                 'Original output:\nPermissionError: Operation not permitted\n'
                 'Permission request: approved (item retry)\nRetry item: retry\nRetry outcome: passed')
        self.assertFalse(active_permission_claim({'outputs': {'commands': entry}}, evidence))
        for text in (entry.replace('Command: make test-python', 'Command: make test-python -k sockets'),
                     entry.replace('cwd: /repo', 'cwd: /other'),
                     entry.replace('cwd: /repo', 'cwd: /repo\ncwd: /other'),
                     entry.replace('Original item: original', 'Original item: other'),
                     entry.replace('Retry item: retry', 'Retry item: other'),
                     entry.replace('Retry item:', 'make lint-css: sandbox denied\nRetry item:'),
                     entry.replace('Permission request:', 'Command: make lint-css\nPermission request:'),
                     entry + '\nmake lint-css: sandbox denied',
                     entry + '\nmake lint-css: PermissionError: Operation not permitted'):
            with self.subTest(text=text):
                self.assertTrue(active_permission_claim({'outputs': {'commands': text}}, evidence))


class GraphQAChecksTests(unittest.IsolatedAsyncioTestCase):
    def context(self, status='done', events=None, role='qa', summary=None, outputs=None, artifacts=None, findings=None):
        text = '```orchestrator-result\n' + json.dumps({
            'status': status, 'summary': summary or ('Sandbox permission restriction' if status == 'blocked' else 'Checks passed'),
            'outputs': outputs or {}, 'findings': findings or [], 'artifacts': artifacts or {}, 'questions': [], 'next': None}) + '\n```'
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

    async def test_history_only_claim_without_events_stops_with_continue(self):
        restriction = 'make test-python: sandbox denied; approval unavailable'
        for report in ({'outputs': {'commands': restriction}},
                       {'outputs': {'permission_retry_evidence': restriction}},
                       {'findings': [{'severity': 'note', 'text': restriction}]},
                       {'artifacts': {'notes': restriction}}):
            with self.subTest(report=report):
                ctx, agent = self.context('blocked', summary='Checks could not finish', **report)
                result = await checks_step().execute(ctx)
                self.assertFalse(result.success)
                self.assertIn('Continue', result.error)
                self.assertFalse(result.output['qa_permission_stop']['verified'])
                self.assertEqual(agent.send_message.await_count, 1)
                service = SimpleNamespace(assess=AsyncMock())
                with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock()) as snapshot:
                    await recover_step(service, ctx, Workflow(name='custom'), checks_step(), result)
                snapshot.assert_not_awaited()
                self.assertEqual(service.assess.await_args.args[3]['boundary'], 'graph_checks')

    async def test_unmatched_history_cannot_borrow_another_commands_recovery(self):
        events = [command(41, 'original'), approval(42),
                  command(43, 'retry', restricted=False, exit_code=0)]
        for history in (
            'make test-python -k sockets (cwd /repo): sandbox denied; approved retry passed',
            'make test-python -k sockets (cwd /repo) failed with '
            'PermissionError: Operation not permitted; approved retry passed',
            'make test-python (cwd /repo) failed with PermissionError: Operation not permitted; '
            'make lint-css: sandbox denied; approved retry passed',
        ):
            for report in ({'outputs': {'commands': history}},
                           {'findings': [{'severity': 'note', 'text': history}]}):
                with self.subTest(history=history, report=report):
                    ctx, agent = self.context('blocked', events, summary='Checks could not finish', **report)
                    result = await checks_step().execute(ctx)
                    self.assertFalse(result.success)
                    self.assertIn('Continue', result.error)
                    stop = result.output['qa_permission_stop']
                    self.assertFalse(stop['verified'])
                    self.assertEqual(stop['evidence']['outstanding_commands'], [])
                    self.assertEqual(agent.send_message.await_count, 1)
                    service = SimpleNamespace(assess=AsyncMock())
                    with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock()) as snapshot:
                        await recover_step(service, ctx, Workflow(name='custom'), checks_step(), result)
                    snapshot.assert_not_awaited()
                    self.assertEqual(service.assess.await_args.args[3]['boundary'], 'graph_checks')

    async def test_recovered_socket_check_preserves_an_unrelated_missing_tool_blocker(self):
        events = [command(41, 'original'), approval(42),
                  command(43, 'retry', restricted=False, exit_code=0),
                  command(44, 'missing-tool', cmd='eslint .', restricted=False, exit_code=127)]
        events[-1]['payload']['item']['aggregatedOutput'] = 'eslint: command not found'
        events[0]['payload']['item']['aggregatedOutput'] = (
            'PermissionError: [Errno 1] Operation not permitted at s.bind')
        summary = 'Missing executable: eslint'
        history = ('make test-python (cwd /repo, item original) initially failed with '
                   'PermissionError: [Errno 1] Operation not permitted at s.bind; sandbox '
                   'permissionRequest approved (item retry); approved retry passed. '
                   'eslint . blocked: eslint: command not found.')
        ctx, agent = self.context('blocked', events, summary=summary,
            outputs={'commands': history, 'not_run': 'none'},
            artifacts={'commands': ['make test-python', 'make test-python', 'eslint .']})
        result = await checks_step().execute(ctx)
        self.assertFalse(result.success)
        self.assertIn(summary, result.error)
        self.assertNotIn('QA did not attempt', result.error)
        self.assertNotIn('qa_permission_stop', result.output)
        self.assertEqual(result.output['_graph']['socket-checks']['summary'], summary)
        self.assertEqual(agent.send_message.await_count, 1)
        ctx.variables.update(result.output)
        ctx.store.one = AsyncMock(return_value={'attempts': 2})
        service = SimpleNamespace(assess=AsyncMock(return_value={'incident_id': 'incident'}))
        with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock(return_value='snapshot')):
            await recover_step(service, ctx, Workflow(name='custom'), checks_step(), result)
        self.assertEqual(service.assess.await_args.args[3]['boundary'], 'step_failure')
        self.assertNotIn('qa_permission_stop', service.assess.await_args.args[3])
        self.assertTrue(service.assess.await_args.kwargs['allow_repair'])

    async def test_multiline_recovered_output_preserves_missing_tool_blocker(self):
        original_output = ('Traceback (most recent call last):\n'
                           '  File "test_socket.py", line 12, in test_bind\n'
                           '    s.bind(("127.0.0.1", 0))\n'
                           'PermissionError: [Errno 1] Operation not permitted')
        events = [command(41, 'original'), approval(42),
                  command(43, 'retry', restricted=False, exit_code=0),
                  command(44, 'missing-tool', cmd='eslint .', restricted=False, exit_code=127)]
        events[0]['payload']['item']['aggregatedOutput'] = original_output
        events[-1]['payload']['item']['aggregatedOutput'] = 'eslint: command not found'
        histories = [
            'make test-python (cwd /repo, item original) initially failed with '
            + original_output + '; sandbox permissionRequest approved (item retry); approved retry passed. '
            'eslint . blocked: eslint: command not found.',
            'Original command: `make test-python`\nOriginal item: original\ncwd: `/repo`\n'
            'Permission request: approved (item retry)\nOriginal output:\n```text\n'
            + original_output + '\n```\nRetry outcome: passed (exit 0)\nRetry item: retry\n'
            'Command: eslint .\ncwd: /repo\nOriginal output: eslint: command not found',
        ]
        for history in histories:
            with self.subTest(history=history):
                ctx, agent = self.context('blocked', events, summary='Missing executable: eslint',
                                          outputs={'commands': history})
                result = await checks_step().execute(ctx)
                self.assertFalse(result.success)
                self.assertIn('Missing executable: eslint', result.error)
                self.assertNotIn('qa_permission_stop', result.output)
                self.assertEqual(agent.send_message.await_count, 1)
                service = SimpleNamespace(assess=AsyncMock(return_value={'incident_id': 'incident'}))
                ctx.store.one = AsyncMock(return_value={'attempts': 2})
                with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock(return_value='snapshot')):
                    await recover_step(service, ctx, Workflow(name='custom'), checks_step(), result)
                self.assertEqual(service.assess.await_args.args[3]['boundary'], 'step_failure')

    async def test_explicit_permission_claim_is_verified_even_after_a_successful_retry(self):
        ctx, _ = self.context('blocked', [command(41, 'original'), approval(42),
            command(43, 'retry', restricted=False, exit_code=0)])
        result = await checks_step().execute(ctx)
        self.assertFalse(result.success)
        stop = result.output['qa_permission_stop']
        self.assertFalse(stop['verified'])
        self.assertEqual(stop['evidence']['outstanding_commands'], [])
        self.assertEqual(stop['evidence']['recovered_commands'][0]['retry'], 43)
        self.assertIn('Continue', result.error)

    async def test_permission_wording_and_saved_restrictions_cannot_bypass_verification(self):
        cases = [
            ('Insufficient permissions to bind sockets', []),
            ('Permission to bind sockets was denied', []),
            ('Checks could not finish', [command(41, 'original')]),
        ]
        for summary, events in cases:
            with self.subTest(summary=summary):
                ctx, agent = self.context('blocked', events, summary=summary)
                result = await checks_step().execute(ctx)
                self.assertFalse(result.success)
                self.assertIn('QA did not attempt the permitted retry', result.error)
                self.assertIn('Continue', result.error)
                self.assertFalse(result.output['qa_permission_stop']['verified'])
                self.assertEqual(agent.send_message.await_count, 1)

    async def test_saved_permission_wording_is_a_restriction_even_with_a_vague_report(self):
        for output in ('Insufficient permissions to bind sockets', 'Permission to bind sockets was denied'):
            with self.subTest(output=output):
                events = [command(41, 'original'), approval(42), command(43, 'retry')]
                for event in (events[0], events[2]):
                    event['payload']['item']['aggregatedOutput'] = output
                ctx, _ = self.context('blocked', events, summary='Checks could not finish')
                result = await checks_step().execute(ctx)
                self.assertTrue(result.output['qa_permission_stop']['verified'])

    async def test_saved_recovery_with_empty_failure_output_retains_deterministic_stop(self):
        ctx, _ = self.context('blocked', [command(41, 'original')])
        failed_pass = await checks_step().execute(ctx)
        ctx.variables.update(failed_pass.output)
        # TaskService reconstructs a failure from the saved checkpoint and incident.
        reconstructed = StepResult(False, error='Saved incident summary')
        service = SimpleNamespace(assess=AsyncMock())
        with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock()) as snapshot:
            result = await recover_step(service, ctx, Workflow(name='custom'), checks_step(), reconstructed)
        self.assertFalse(result.success)
        self.assertIn('QA did not attempt the permitted retry', result.error)
        self.assertIn('Continue', result.error)
        self.assertEqual(result.output['qa_permission_stop'], failed_pass.output['qa_permission_stop'])
        snapshot.assert_not_awaited()
        self.assertEqual(service.assess.await_args.args[3]['boundary'], 'graph_checks')
        self.assertNotIn('allow_repair', service.assess.await_args.kwargs)

    async def test_saved_stop_cannot_guard_a_different_step(self):
        ctx, _ = self.context('blocked', [command(41, 'original')])
        failed_pass = await checks_step().execute(ctx)
        ctx.variables.update(failed_pass.output)
        other = checks_step()
        other.step_id = 'other-checks'
        ctx.store.one = AsyncMock(return_value={'attempts': 2})
        service = SimpleNamespace(assess=AsyncMock(return_value={'incident_id': 'incident'}))
        with patch('orchestrator.recovery_actions.task_snapshot', AsyncMock(return_value='snapshot')):
            await recover_step(service, ctx, Workflow(name='custom'), other, StepResult(False, error='Other failure'))
        self.assertEqual(service.assess.await_args.args[3]['boundary'], 'step_failure')
        self.assertNotIn('qa_permission_stop', service.assess.await_args.args[3])

    async def test_fresh_pass_clears_and_persists_old_stop_before_even_an_early_failure(self):
        ctx, _ = self.context('blocked', [command(41, 'original')])
        failed_pass = await checks_step().execute(ctx)
        ctx.variables.update(failed_pass.output)
        snapshots = []
        async def persist():
            snapshots.append(deepcopy(ctx.variables))
        ctx.persist = AsyncMock(side_effect=persist)
        ctx.get_agent_for_role = lambda role: None
        result = await checks_step().execute(ctx)
        self.assertFalse(result.success)
        self.assertNotIn('qa_permission_stop', ctx.variables)
        self.assertNotIn('qa_permission_stop', snapshots[0])
        self.assertNotIn('qa_permission_stop', result.output)

    async def test_fresh_pass_replaces_previous_permission_stop(self):
        ctx, _ = self.context('blocked', [command(41, 'original')])
        first = await checks_step().execute(ctx)
        ctx.variables.update(first.output)
        second = await checks_step().execute(ctx)
        self.assertEqual(second.output['qa_permission_stop']['threads'], ['pass-two'])
        self.assertEqual(first.output['qa_permission_stop']['threads'], ['pass-one'])
        self.assertNotIn('qa_permission_stop', ctx.variables)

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


class CommandApprovalPersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_approval_is_saved_by_observed_stream_and_verifies_a_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            store = StateStore(Path(directory) / 'state.db')
            await store.init()
            try:
                role = RoleConfig(name='qa')
                agent = CodexAgent('qa-agent', role, port=9999)
                agent.store = store
                agent.task_id = 'task'
                await store.write("INSERT INTO repositories VALUES ('repo','Repo',?,'git',1,'now','now')", (directory,))
                await store.write("INSERT INTO workspaces VALUES ('workspace','repo','worktree',?,'task','sha','active','now','now')", (directory,))
                await store.write("INSERT INTO tasks (task_id,workspace_id,title,prompt,kind,settings_json,fingerprint,created_at,updated_at) VALUES ('task','workspace','Checks','Checks','workflow','{}','','now','now')")
                await store.save_agent(AgentRecord('qa-agent', 'qa', 'codex', config=asdict(role)))
                agent._threads['thread'] = ThreadInfo('thread', 'qa-agent', '/repo')
                original_saved = asyncio.Event()
                append_events = store.append_events
                async def record(events):
                    await append_events(events)
                    if any(row[4] == 'original' and row[5] == 'item/completed' for row in events):
                        original_saved.set()
                store.append_events = record
                approval_request = JSONRPCRequest('item/commandExecution/requestApproval', {
                    'threadId': 'thread', 'turnId': 'turn', 'itemId': 'retry',
                    'command': 'make test-python', 'cwd': '/repo'})
                async def respond(response):
                    queue = agent._event_queues['thread']
                    # Completion arrives immediately after the approval reply.
                    # The request must already be ahead of it in the thread queue.
                    self.assertEqual(queue.qsize(), 1)
                    self.assertEqual(response['result']['decision'], 'approve')
                    await queue.put(StreamEvent('item/completed', command(0, 'retry')['payload']))
                    await queue.put(StreamEvent('turn/completed', {'turn': {'status': 'completed'}}))
                agent._send_raw = AsyncMock(side_effect=respond)
                producer = None
                async def start_turn(method, params, timeout):
                    nonlocal producer
                    self.assertEqual(method, 'turn/start')
                    await agent._event_queues['thread'].put(StreamEvent('item/completed', command(0, 'original')['payload']))
                    async def request_approval():
                        await original_saved.wait()
                        await agent._handle_server_request(approval_request)
                    producer = asyncio.create_task(request_approval())
                    return {'turn': {'id': 'turn'}}
                agent._request = AsyncMock(side_effect=start_turn)
                try:
                    async with asyncio.timeout(5):
                        result = await agent.send_message('thread', 'Run checks')
                        await producer
                finally:
                    if producer:
                        if not producer.done():
                            producer.cancel()
                        await asyncio.gather(producer, return_exceptions=True)
                self.assertTrue(result.ok)
                saved = await store.rows('SELECT * FROM task_events WHERE agent_id=? ORDER BY id', ('qa-agent',))
                requests = [row for row in saved if row['kind'] == approval_request.method]
                self.assertEqual(len(requests), 1)
                self.assertEqual(requests[0]['payload']['_decision'], 'approve')
                self.assertEqual(requests[0]['payload']['command'], 'make test-python')
                self.assertEqual(requests[0]['task_id'], 'task')
                self.assertEqual(requests[0]['thread_id'], 'thread')
                self.assertEqual(requests[0]['item_id'], 'retry')
                self.assertFalse(any(row['kind'] == 'item/autoApprovalReview/completed' for row in saved))
                self.assertTrue(permission_retry_evidence(saved, '/repo')['verified'])
            finally:
                await store.close()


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
