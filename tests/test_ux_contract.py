"""UX records and evidence ownership; no providers or live application state."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from orchestrator.workflows.engine import _execution
from orchestrator.workflows.steps import StepResult
from orchestrator.workflows.ux_contract import (
    DIMENSIONS, REQUIRED_DIMENSIONS, UXApplicabilityStep, begin_attempt, finish_attempt,
    parse_ux_record, require_ux_ready, source_refs, validate_criterion_mapping,
    validate_ux_plan, validate_consultation_dispositions, validate_readonly_roles,
)


def response(record, marker=''):
    return 'Keep the recovery action visible beside the current blocker.\n```ux_record\n' + json.dumps(record) + '\n```' + ('\n' + marker if marker else '')


def plan_record():
    return {'version': 1, 'kind': 'plan', 'applicability': {
        'impact': 'material', 'rationale': 'Changes where the next action is found.',
        'assessed_scope': 'Keep the current recovery action visible.', 'source': ['view.py:1']},
        'criteria': [{'id': 'UX-1', 'statement': 'Current recovery is visible without opening history.', 'applicable': True}],
        'dimensions': {key: {'decision': 'Place current recovery beside the current blocker; history is optional.',
                              'criterion_ids': ['UX-1']} for key in DIMENSIONS}}


class UXRecordTests(unittest.TestCase):
    def test_complete_plan_and_exactly_one_record(self):
        record = parse_ux_record(response(plan_record()), 'plan')
        self.assertEqual(validate_ux_plan(record)[0]['id'], 'UX-1')
        for text in ('', 'COMPLETE', '# Plan\nCOMPLETE', response(record) + '\n' + response(record),
                     'Reason\n```ux_record\n{"version":1,"version":1,"kind":"plan"}\n```'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_ux_record(text, 'plan')

    def test_invalid_dimensions_ids_and_placeholders(self):
        for mutate in (
            lambda p: p['dimensions'].pop('states_recovery'),
            lambda p: p['criteria'].append(copy.deepcopy(p['criteria'][0])),
            lambda p: p['dimensions']['proposal'].update(criterion_ids=['UX-99']),
            lambda p: p['dimensions']['components'].update(decision='TODO'),
            lambda p: p['dimensions']['actions'].update(decision='# Actions'),
        ):
            record = plan_record()
            mutate(record)
            with self.assertRaises(ValueError):
                validate_ux_plan(record)

    def test_optional_dimensions_may_be_omitted_without_losing_required_criteria(self):
        record = plan_record()
        for key in set(DIMENSIONS) - set(REQUIRED_DIMENSIONS):
            record['dimensions'].pop(key)
        self.assertEqual(validate_ux_plan(record)[0]['id'], 'UX-1')

    def test_mapping_requires_every_known_id(self):
        record = {'kind': 'architecture_mapping', 'criteria': []}
        with self.assertRaisesRegex(ValueError, 'criterion mappings'):
            validate_criterion_mapping(record, plan_record()['criteria'])
        record['criteria'] = [{'id': 'UX-2', 'disposition': 'retained', 'rationale': 'Uses existing controls.'}]
        with self.assertRaisesRegex(ValueError, 'unknown criterion'):
            validate_criterion_mapping(record, plan_record()['criteria'])

    def test_required_advice_cannot_disappear_behind_deferral(self):
        advice = [{'id': 'advice', 'record': {'recommendations': [{'id': 'R1', 'required': True}]}}]
        with self.assertRaisesRegex(ValueError, 'Missing consultation'):
            validate_consultation_dispositions({}, advice)
        record = {'consultations': [{'consultation_id': 'advice', 'recommendation_id': 'R1',
            'disposition': 'deferred', 'rationale': 'Needs a source correction.'}]}
        with self.assertRaisesRegex(ValueError, 'Required advice'):
            validate_consultation_dispositions(record, advice)
        validate_consultation_dispositions(record, advice, approving=False)
        record['consultations'][0]['disposition'] = 'adopted'
        validate_consultation_dispositions(record, advice)

    def test_saved_writable_assessment_role_blocks_without_rewriting_it(self):
        workflow = SimpleNamespace(ux_policy_version=1, name='small-change')
        roles = {'reviewer': {'sandbox': 'workspace-write'}}
        original = copy.deepcopy(roles)
        with self.assertRaisesRegex(ValueError, 'saved read-only role'):
            validate_readonly_roles(workflow, roles)
        self.assertEqual(original, roles)

    def test_source_paths_cannot_escape_the_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'view.py').write_text('view = True\n')
            ctx = SimpleNamespace(variables={'cwd': directory})
            source_refs(ctx, ['view.py:1'])
            for ref in ('../outside.py:1', '/etc/passwd:1', 'view.py', 'view.py:0'):
                with self.subTest(ref=ref), self.assertRaises(ValueError):
                    source_refs(ctx, [ref])


class UXAttemptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        Path(self.directory.name, 'view.py').write_text('view = True\n')
        self.ctx = SimpleNamespace(run_id='run', variables={
            'task_id': 'task', 'cwd': self.directory.name, 'task_description': 'Keep recovery visible',
            '_ux_policy_version': 1, '_ux_workflow': 'small-change'},
            persist=AsyncMock(), ensure_execution_owner=AsyncMock())
        self.step = UXApplicabilityStep()
        self.snapshot = patch('orchestrator.workflows.ux_contract.task_snapshot', AsyncMock(return_value='snapshot'))
        self.snapshot.start()
        self.addCleanup(self.snapshot.stop)
        token = _execution.set('execution-1')
        self.addCleanup(_execution.reset, token)

    async def exempt(self):
        aid = await begin_attempt(self.ctx, self.step, 'applicability')
        record = {'version': 1, 'kind': 'applicability', 'impact': 'exempt',
            'rationale': 'Restores the existing label without new user decisions.',
            'assessed_scope': 'Restore the existing label only.', 'source': ['view.py:1']}
        result = await finish_attempt(self.ctx, self.step, 'applicability', aid,
                                    StepResult(True, {'ux_applicability': response(record)}))
        self.ctx.variables.update(result.output)
        return aid, result

    async def test_exemption_has_owned_terminal_attempt_and_raw_output(self):
        aid, result = await self.exempt()
        self.assertTrue(result.success, result.error)
        self.assertEqual(require_ux_ready(self.ctx, 'implementation')['applicability']['artifact_id'], aid)
        self.assertEqual(result.output['ux_contract']['artifacts'][0]['outcome'], 'exempt')
        self.assertIn('ux_applicability', result.output)

    async def test_duplicate_terminal_output_cannot_reverse_outcome(self):
        aid, result = await self.exempt()
        late = await finish_attempt(self.ctx, self.step, 'applicability', aid,
                                    StepResult(True, {'ux_applicability': 'late failure'}))
        self.assertFalse(late.success)
        self.assertEqual(self.ctx.variables['ux_contract']['artifacts'][0]['outcome'], 'exempt')

    async def test_different_execution_supersedes_old_attempt(self):
        old = await begin_attempt(self.ctx, self.step, 'applicability')
        token = _execution.set('execution-2')
        try:
            newer = await begin_attempt(self.ctx, self.step, 'applicability')
            self.assertEqual(self.ctx.variables['ux_contract']['artifacts'][-1]['supersedes'], old)
            result = await finish_attempt(self.ctx, self.step, 'applicability', old,
                                         StepResult(True, {'ux_applicability': response(plan_record())}))
            self.assertFalse(result.success)
            self.assertNotEqual(old, newer)
        finally:
            _execution.reset(token)

    async def test_missing_output_preserves_attempt_and_blocks_handoff(self):
        aid = await begin_attempt(self.ctx, self.step, 'applicability')
        result = await finish_attempt(self.ctx, self.step, 'applicability', aid,
                                    StepResult(True, {'ux_applicability': 'COMPLETE'}))
        self.ctx.variables.update(result.output)
        self.assertFalse(result.success)
        self.assertEqual(result.output['ux_applicability'], 'COMPLETE')
        self.assertEqual(result.output['ux_contract']['artifacts'][0]['outcome'], 'incomplete')
        with self.assertRaises(ValueError):
            require_ux_ready(self.ctx, 'implementation')

    async def test_changed_request_or_forged_owner_cannot_reuse_exemption(self):
        await self.exempt()
        self.ctx.variables['task_description'] = 'Redesign the timeline'
        with self.assertRaisesRegex(ValueError, 'Request changed'):
            require_ux_ready(self.ctx, 'repair')
        self.ctx.variables['task_id'] = 'another-task'
        with self.assertRaisesRegex(ValueError, 'different task/run'):
            require_ux_ready(self.ctx, 'repair')


class UXOwnershipTests(unittest.IsolatedAsyncioTestCase):
    def context(self, *, latest='execution', archived=None, status='active'):
        from orchestrator.workflows.engine import WorkflowContext
        store = SimpleNamespace(one=AsyncMock(side_effect=[
            {'status': 'active', 'task_id': 'task', 'run_id': 'run', 'step_id': 'assess', 'parent_id': None},
            {'execution_id': latest}]),
            get_workflow_run=AsyncMock(return_value=SimpleNamespace(status='running')),
            task=AsyncMock(return_value={'archived_at': archived, 'status': status}))
        return WorkflowContext('run', None, store, None, {'task_id': 'task', '_ux_policy_version': 1})

    async def test_newer_execution_cancellation_and_archive_fences(self):
        for options, message in (({'latest': 'new-execution'}, 'newer execution'),
                                  ({'archived': 'now'}, 'cancelled or archived'),
                                  ({'status': 'cancelled'}, 'cancelled or archived')):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                await self.context(**options).ensure_execution_owner('execution')
        await self.context().ensure_execution_owner('execution')

    async def test_generic_recovery_cannot_repair_missing_ux(self):
        from orchestrator.recovery_actions import recover_step
        service = SimpleNamespace(assess=AsyncMock())
        failure = StepResult(False, {'ux_gate_failure': {'requirement': 'Missing UX criteria'}}, error='UX gate')
        result = await recover_step(service, SimpleNamespace(variables={}), None, None, failure)
        self.assertIs(result, failure)
        service.assess.assert_not_awaited()


class UXScopeAndConsultationTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = UXAttemptTests.asyncSetUp
    exempt = UXAttemptTests.exempt

    async def test_material_impact_saves_validated_scope_proposal_before_edits(self):
        aid = await begin_attempt(self.ctx, self.step, 'applicability')
        record = {'version': 1, 'kind': 'applicability', 'impact': 'material',
                  'rationale': 'The request relocates primary actions.',
                  'assessed_scope': 'Reorganize recovery actions.', 'source': ['view.py:1']}
        proposal = {'title': 'Plan recovery actions', 'disposition': 'separate', 'workflow': 'ui-small',
                    'reason': 'Placement needs a UX decision before editing.',
                    'prompt': 'Plan the action placement; preserve the local-only validation restrictions.',
                    'context': 'Existing source was assessed; no implementation has run.', 'required_inputs': []}
        text = response(record) + '\n```scope-suggestions\n' + json.dumps([proposal]) + '\n```\nSCOPE_ESCALATION'
        result = await finish_attempt(self.ctx, self.step, 'applicability', aid,
                                     StepResult(True, {'ux_applicability': text}))
        self.assertFalse(result.success)
        self.assertEqual(result.output['scope_suggestions'][0]['workflow'], 'ui-small')
        self.assertEqual(result.output['ux_contract']['artifacts'][0]['outcome'], 'blocked')
        self.assertNotIn('active_plan_id', {k: v for k, v in result.output['ux_contract'].items() if v})

    async def test_implementation_escalation_without_split_keeps_report_as_scope_stop(self):
        await self.exempt()
        step = SimpleNamespace(step_id='validation-repair', output_key='implementation', role='implementer')
        aid = await begin_attempt(self.ctx, step, 'implementation_mapping')
        text = 'The failing suites are outside this task scope.\nSCOPE_ESCALATION'
        result = await finish_attempt(self.ctx, step, 'implementation_mapping', aid,
                                      StepResult(True, {'implementation': text}))
        self.assertFalse(result.success)
        self.assertEqual(result.output['implementation'], text)
        self.assertEqual(result.output['scope_suggestions'], [])
        self.assertIn('structured task split', result.output['scope_suggestions_error'])

    async def test_incomplete_consultation_does_not_set_repeat_protection(self):
        await self.exempt()
        step = SimpleNamespace(step_id='ux-consult', output_key='ux_consultation')
        aid = await begin_attempt(self.ctx, step, 'consultation')
        result = await finish_attempt(self.ctx, step, 'consultation', aid,
            StepResult(True, {'ux_consultation': 'COMPLETE', 'ux-consult_commit': 'head'}))
        self.assertFalse(result.success)
        self.assertNotIn('ux-consult_commit', result.output)
        self.assertEqual(result.output['ux_consultation'], 'COMPLETE')


class UXRevisionRecordTests(unittest.TestCase):
    def test_nested_applicability_is_an_object(self):
        for value in ([], None, 'material', True):
            record = plan_record()
            record['applicability'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'object'):
                validate_ux_plan(record)

    def test_replanning_reconciles_every_old_criterion(self):
        from orchestrator.workflows.ux_contract import validate_plan_lineage
        previous = {'record': plan_record()}
        record = plan_record()
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            validate_plan_lineage(record, previous)
        record['reconciliation'] = [{'id': 'UX-1', 'disposition': 'retained',
                                     'rationale': 'The recovery requirement is unchanged.'}]
        validate_plan_lineage(record, previous)
        record['criteria'][0]['statement'] = 'Recovery can be hidden.'
        with self.assertRaisesRegex(ValueError, 'Retained criterion changed'):
            validate_plan_lineage(record, previous)
        record['criteria'][0].update(id='UX-2', predecessor='UX-1')
        record['reconciliation'][0].update(disposition='replaced', replacement_id='UX-2')
        validate_plan_lineage(record, previous)
        record['reconciliation'][0]['replacement_id'] = 'UX-3'
        with self.assertRaisesRegex(ValueError, 'Replacement requires'):
            validate_plan_lineage(record, previous)

    def test_writable_architect_cannot_plan_before_applicability(self):
        for name in ('backend-feature', 'bugfix'):
            workflow = SimpleNamespace(ux_policy_version=1, name=name)
            with self.subTest(workflow=name), self.assertRaisesRegex(ValueError, 'architect'):
                validate_readonly_roles(workflow, {'reviewer': {'sandbox': 'read-only'},
                                                 'architect': {'sandbox': 'workspace-write'}})


class UXRevisionAttemptTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = UXAttemptTests.asyncSetUp
    exempt = UXAttemptTests.exempt
    async def test_malformed_plan_retains_raw_output_as_gate_failure(self):
        step = SimpleNamespace(step_id='ux-assess', output_key='ux_assessment')
        aid = await begin_attempt(self.ctx, step, 'plan')
        record = plan_record()
        record['applicability'] = []
        raw = response(record)
        result = await finish_attempt(self.ctx, step, 'plan', aid,
                                      StepResult(True, {'ux_assessment': raw}))
        self.assertFalse(result.success)
        self.assertEqual(result.output['ux_assessment'], raw)
        self.assertEqual(result.output['ux_gate_failure']['owning_step'], 'ux-assess')
        self.assertEqual(result.output['ux_contract']['artifacts'][-1]['outcome'], 'incomplete')

    async def test_failed_review_revokes_approval_and_preserves_handoffs(self):
        await self.exempt()
        self.ctx.variables.update(review_decision='approved', review_commit='snapshot')
        step = SimpleNamespace(step_id='review', output_key='review_text')
        aid = await begin_attempt(self.ctx, step, 'review_mapping')
        self.assertIsNone(self.ctx.variables['review_decision'])
        result = await finish_attempt(self.ctx, step, 'review_mapping', aid,
            StepResult(True, {'review_text': 'APPROVED', 'review_decision': 'approved', 'review_commit': 'snapshot'}))
        self.assertFalse(result.success)
        self.assertIsNone(result.output['review_decision'])
        self.assertIsNone(result.output['review_commit'])
        self.assertEqual(result.output['ux_contract']['handoffs'], [])

    async def test_snapshot_failure_does_not_promote_advice(self):
        await self.exempt()
        state = self.ctx.variables['ux_contract']
        state['pending_consultation'] = {'question': 'Which action is primary?', 'criterion_ids': [],
                                        'source_commit': 'snapshot', 'plan_id': None}
        step = SimpleNamespace(step_id='ux-consult', output_key='ux_consultation')
        aid = await begin_attempt(self.ctx, step, 'consultation')
        record = {'version': 1, 'kind': 'consultation', 'question': 'Which action is primary?',
                  'criterion_ids': [], 'advice': 'Keep recovery beside the blocker.', 'source': ['view.py:1'],
                  'recommendations': [{'id': 'R1', 'advice': 'Expose recovery.', 'required': True}]}
        with patch('orchestrator.workflows.ux_contract.task_snapshot', AsyncMock(return_value='changed')):
            result = await finish_attempt(self.ctx, step, 'consultation', aid,
                StepResult(True, {'ux_consultation': response(record), 'consultation_commit': 'snapshot'}))
        self.assertFalse(result.success)
        self.assertEqual(result.output['ux_contract']['consultations'], [])
        self.assertNotIn('ux-consult_commit', result.output)
        self.assertEqual(result.output['ux_contract']['artifacts'][-1]['record'], record)

    async def test_changed_architecture_invalidates_exemption(self):
        self.ctx.variables['plan'] = 'Keep established API behavior.'
        await self.exempt()
        self.ctx.variables['plan'] = 'Add a confirmation screen.'
        with self.assertRaisesRegex(ValueError, 'directions changed'):
            require_ux_ready(self.ctx, 'implementation')


class UXPersistenceRevisionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from orchestrator.state.store import StateStore, WorkflowRunRecord
        from orchestrator.workflows.engine import WorkflowContext
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = StateStore(Path(directory.name) / 'state.db')
        await self.store.init()
        self.addAsyncCleanup(self.store.close)
        self.record = WorkflowRunRecord('run', 'small-change', status='running',
            state={'_operation_generation': 'operation-1', 'checkpoint': {'next_step': 'review'}})
        await self.store.save_workflow_run(self.record)
        self.record = await self.store.get_workflow_run('run')
        self.ctx = WorkflowContext('run', None, self.store, None, {'_ux_policy_version': 1})
        self.ctx._persist_revision = self.record.updated_at
        self.ctx._persist_generation = 'operation-1'
        token = _execution.set(None)
        self.addCleanup(_execution.reset, token)

    async def execution(self, eid, step='review', parent=None):
        await self.store.write(
            'INSERT INTO step_executions '
            '(execution_id,run_id,step_id,attempt,parent_id,dependencies_json,status,created_at,updated_at) '
            "VALUES (?,'run',?,1,?,'[]','active','now','now')", (eid, step, parent))

    async def test_reloading_newer_record_cannot_rebase_old_context(self):
        from orchestrator.workflows.engine import WorkflowContext
        newer = WorkflowContext('run', None, self.store, None, {'_ux_policy_version': 1})
        newer._persist_revision = self.record.updated_at
        newer._persist_generation = 'operation-1'
        await newer.save_owned_run(await self.store.get_workflow_run('run'))
        with self.assertRaisesRegex(ValueError, 'ownership changed'):
            await self.ctx.save_owned_run(await self.store.get_workflow_run('run'))

    async def test_generation_is_checked_even_with_matching_timestamp(self):
        await self.store.write("UPDATE workflow_runs SET state_json=? WHERE run_id='run'",
            (json.dumps({'_operation_generation': 'operation-2'}),))
        with self.assertRaisesRegex(ValueError, 'ownership changed'):
            await self.ctx.save_owned_run(await self.store.get_workflow_run('run'))

    async def test_new_root_with_different_step_invalidates_delayed_child(self):
        await self.execution('root-1', 'validate')
        await self.execution('child-1', 'ux-consult', 'root-1')
        await self.execution('root-2', 'review')
        token = _execution.set('child-1')
        try:
            with self.assertRaisesRegex(ValueError, 'superseded'):
                await self.ctx.save_owned_run(self.record)
        finally:
            _execution.reset(token)

    async def test_terminal_attempt_cannot_persist_delayed_success(self):
        await self.execution('child')
        await self.store.write("UPDATE step_executions SET status='failed' WHERE execution_id='child'")
        token = _execution.set('child')
        try:
            with self.assertRaisesRegex(ValueError, 'Terminal execution'):
                await self.ctx.save_owned_run(self.record)
        finally:
            _execution.reset(token)


class UXChildContinuationTests(unittest.TestCase):
    def test_failed_child_gate_resumes_at_its_owner(self):
        from orchestrator.state.store import WorkflowRunRecord
        from orchestrator.workflows.engine import Workflow, continuation_checkpoint
        from orchestrator.workflows.steps import AssignStep
        workflow = Workflow('feature', ux_policy_version=1, steps=[
            AssignStep('review', role='reviewer', message_template='Review'),
            AssignStep('ux-consult', role='senior-ux-designer', message_template='Consult'),
            AssignStep('validate', role='qa', message_template='Validate')])
        for owner in ('review', 'ux-consult'):
            record = WorkflowRunRecord('run', 'feature', status='failed', state={
                'checkpoint': {'next_step': 'validate', 'iteration': 5, 'ux_policy_version': 1,
                               'variables': {'ux_gate_failure': {'owning_step': owner,
                                              'mapping_kind': 'review_mapping' if owner == 'review' else 'consultation'}}}})
            with self.subTest(owner=owner):
                self.assertEqual(continuation_checkpoint(workflow, record)['next_step'], owner)

    def test_validation_cannot_resume_over_an_unfinished_child(self):
        from orchestrator.workflows.validation import FinalValidationStep
        failure = {'owning_step': 'ux-consult', 'requirement': 'Advice is incomplete',
                   'mapping_kind': 'consultation'}
        # No cwd, agents or environment: the gate must stop before accessing them.
        ctx = SimpleNamespace(variables={'ux_gate_failure': failure})
        import asyncio
        result = asyncio.run(FinalValidationStep(step_id='validate', reviews=[]).execute(ctx))
        self.assertFalse(result.success)
        self.assertEqual(result.output['ux_gate_failure'], failure)


class UXSecondRevisionTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = UXAttemptTests.asyncSetUp
    exempt = UXAttemptTests.exempt

    async def test_canonical_approval_cannot_defer_required_advice(self):
        for marker in ('approved', '  ApPrOvEd  ', '\tAPPROVED'):
            with self.subTest(marker=marker):
                await self.exempt()
                self.ctx.variables['ux_contract']['consultations'] = [{
                    'id': 'advice', 'record': {'recommendations': [{'id': 'R1', 'required': True}]}}]
                step = SimpleNamespace(step_id='review', output_key='review_text')
                aid = await begin_attempt(self.ctx, step, 'review_mapping')
                record = {'version': 1, 'kind': 'review_mapping', 'plan_id': None, 'criteria': [],
                          'consultations': [{'consultation_id': 'advice', 'recommendation_id': 'R1',
                              'disposition': 'deferred', 'rationale': 'Needs further source changes.'}]}
                result = await finish_attempt(self.ctx, step, 'review_mapping', aid,
                    StepResult(True, {'review_text': response(record, marker), 'review_decision': 'approved'}))
                self.assertFalse(result.success)
                self.assertIn('Required advice', result.error)
                self.assertIsNone(result.output['review_decision'])

    async def test_canonical_approval_cannot_ignore_required_criterion_changes(self):
        self.ctx.variables['_ux_workflow'] = 'feature'
        step = SimpleNamespace(step_id='ux-assess', output_key='ux_assessment')
        aid = await begin_attempt(self.ctx, step, 'plan')
        result = await finish_attempt(self.ctx, step, 'plan', aid,
            StepResult(True, {'ux_assessment': response(plan_record())}))
        self.assertTrue(result.success, result.error)
        self.ctx.variables.update(result.output)
        step = SimpleNamespace(step_id='review', output_key='review_text')
        aid = await begin_attempt(self.ctx, step, 'review_mapping')
        record = {'version': 1, 'kind': 'review_mapping', 'plan_id': self.ctx.variables['ux_contract']['active_plan_id'],
                  'criteria': [{'id': 'UX-1', 'disposition': 'changes_required',
                    'rationale': 'Recovery is still hidden.', 'evidence': ['view.py:1'], 'uncertainty': 'Source only.'}]}
        result = await finish_attempt(self.ctx, step, 'review_mapping', aid,
            StepResult(True, {'review_text': response(record, '  approved  '), 'review_decision': 'approved'}))
        self.assertFalse(result.success)
        self.assertIn('required criterion corrections', result.error)

    async def test_writable_readonly_role_stops_before_dispatch(self):
        from orchestrator.workflows.steps import AssignStep
        workflow = SimpleNamespace(name='backend-feature', ux_policy_version=1)
        roles = {'reviewer': {'sandbox': 'read-only'}, 'architect': {'sandbox': 'workspace-write'}}
        with self.assertRaisesRegex(ValueError, 'read-only role architect'):
            validate_readonly_roles(workflow, roles)
        self.ctx.get_agent_for_role = lambda role: SimpleNamespace(role=SimpleNamespace(sandbox='workspace-write'))
        step = AssignStep('feedback-plan', role='planner', message_template='Plan')
        with patch.object(step, '_execute', AsyncMock()) as dispatch:
            result = await step.execute(self.ctx)
        self.assertFalse(result.success)
        dispatch.assert_not_awaited()

    async def test_pr_repair_retries_absent_applicability_without_editing(self):
        from orchestrator.workflows.pr_completion import RepairCompletionStep
        self.ctx.variables['ux_contract'] = {'version': 1, 'task_id': 'task', 'run_id': 'run',
                                           'applicability': None, 'artifacts': []}
        failure = StepResult(False, {'ux_gate_failure': {'owning_step': 'repair-ux-applicability'}}, error='Incomplete')
        self.ctx.execute_step = AsyncMock(return_value=failure)
        result = await RepairCompletionStep('repair').execute(self.ctx)
        self.assertIs(result, failure)
        self.ctx.execute_step.assert_awaited_once()
        self.assertEqual(self.ctx.execute_step.call_args.args[0].step_id, 'repair-ux-applicability')

    def test_pr_applicability_child_resumes_through_repair_parent(self):
        from orchestrator.state.store import WorkflowRunRecord
        from orchestrator.workflows.engine import Workflow, continuation_checkpoint
        from orchestrator.workflows.pr_completion import RepairCompletionStep
        workflow = Workflow('pr-completion', ux_policy_version=1, steps=[RepairCompletionStep('repair')])
        record = WorkflowRunRecord('run', 'pr-completion', status='failed', state={'checkpoint': {
            'next_step': 'repair', 'iteration': 2, 'ux_policy_version': 1,
            'variables': {'ux_gate_failure': {'owning_step': 'repair-ux-applicability', 'mapping_kind': 'applicability'}}}})
        self.assertEqual(continuation_checkpoint(workflow, record)['next_step'], 'repair')


class UXActiveCheckpointWriterTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = UXPersistenceRevisionTests.asyncSetUp

    async def test_ci_checkpoint_keeps_context_revision_current(self):
        from orchestrator.workflows.pr_completion import _checkpoint
        self.ctx.bus = SimpleNamespace(publish=AsyncMock())
        await _checkpoint(self.ctx, 'monitor', {'mr_ci_status': 'pending'})
        await self.ctx.persist()
        saved = await self.store.get_workflow_run('run')
        self.assertEqual(saved.updated_at, self.ctx._persist_revision)
        self.assertEqual(saved.state['checkpoint']['variables']['mr_ci_status'], 'pending')

    async def test_publication_verification_keeps_context_revision_current(self):
        from orchestrator.workflows.merge_request import VerifyMergeRequestStep
        from orchestrator.workflows.steps import AssignStep
        self.ctx.bus = SimpleNamespace(publish=AsyncMock())
        self.ctx.variables.update(mr_status='created', mr_url='https://example.test/pr/1')
        with patch.object(AssignStep, 'execute', AsyncMock(return_value=StepResult(True, {'mr_ci_report': 'CI_GREEN'}))):
            result = await VerifyMergeRequestStep('verify-mr').execute(self.ctx)
        self.assertTrue(result.success)
        await self.ctx.persist()
        saved = await self.store.get_workflow_run('run')
        self.assertEqual(saved.updated_at, self.ctx._persist_revision)
        self.assertEqual(saved.state['checkpoint']['variables']['mr_ci_status'], 'green')
