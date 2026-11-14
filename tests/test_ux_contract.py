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
    DIMENSIONS, UXApplicabilityStep, begin_attempt, finish_attempt,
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
            lambda p: p['dimensions'].pop('actions'),
            lambda p: p['criteria'].append(copy.deepcopy(p['criteria'][0])),
            lambda p: p['dimensions']['proposal'].update(criterion_ids=['UX-99']),
            lambda p: p['dimensions']['components'].update(decision='TODO'),
            lambda p: p['dimensions']['actions'].update(decision='# Actions'),
        ):
            record = plan_record()
            mutate(record)
            with self.assertRaises(ValueError):
                validate_ux_plan(record)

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

    async def test_incomplete_consultation_does_not_set_repeat_protection(self):
        await self.exempt()
        step = SimpleNamespace(step_id='ux-consult', output_key='ux_consultation')
        aid = await begin_attempt(self.ctx, step, 'consultation')
        result = await finish_attempt(self.ctx, step, 'consultation', aid,
            StepResult(True, {'ux_consultation': 'COMPLETE', 'ux-consult_commit': 'head'}))
        self.assertFalse(result.success)
        self.assertNotIn('ux-consult_commit', result.output)
        self.assertEqual(result.output['ux_consultation'], 'COMPLETE')
