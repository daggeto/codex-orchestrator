"""Dependency recovery must reach implementation without skipping source review."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from orchestrator.workflows.builtins import backend_feature_workflow
from orchestrator.workflows.steps import StepResult


class ValidationRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def recover(self, *, setup_blocker=None, qa_blocker=None, resume=False,
                      persistent=False, commit_repair=True, repair_result=None):
        workflow = backend_feature_workflow()
        variables = dict(workflow.initial_variables, cwd='/repo',
                         review_decision='approved', review_commit='head')
        if resume:
            variables.update(
                validation_resume_request='continue-request',
                validation_report='Previous typecheck: missing @types/node',
                validation_stop={'kind': 'environment', 'reason': 'Missing declaration'},
                validation_attempt_0={'commit': 'head'},
            )
        ctx = SimpleNamespace(variables=variables, persist=AsyncMock())
        state = {'head': 'head', 'repairs': 0, 'qa': 0}
        steps, evidence = [], []

        async def git(root, *args):
            return state['head'] if args == ('git', 'rev-parse', 'HEAD') else ''

        async def execute(step):
            steps.append(step.step_id)
            unresolved = persistent or state['repairs'] == 0
            if step.step_id == 'validation-prepare':
                evidence.append(variables['validation_environment_evidence'])
                blocked = setup_blocker and unresolved
                return StepResult(True, output={'validation_environment_report': json.dumps({
                    'status': 'blocked' if blocked else 'ready',
                    'blocker_kind': setup_blocker if blocked else None,
                    'reason': f'Missing dependency declaration {state["repairs"]}' if blocked else 'Ready',
                    'action': 'Repair the dependency declaration' if blocked else '',
                    'commands': [], 'qa_instructions': 'Use checkout-local tools',
                })})
            if step.step_id == 'validation-qa':
                state['qa'] += 1
                checks = [dict(category=category, command='check-' + category,
                               status='passed', reason='Passed')
                          for category in ('tests', 'typecheck', 'lint')]
                if qa_blocker and unresolved:
                    checks[1].update(status='blocked', blocker_kind=qa_blocker,
                                     reason='Missing Node declarations', action='Repair dependencies')
                return StepResult(True, output={'validation_report': json.dumps({
                    'attempt_id': variables['validation_attempt_id'],
                    'commit': state['head'], 'checks': checks,
                })})
            if step.step_id == 'validation-repair':
                self.assertIn('Manifest and lockfile edits', step.message_template)
                self.assertTrue(step.thread_key.startswith('validation-repair:'))
                state['repairs'] += 1
                if repair_result:
                    return repair_result
                if commit_repair:
                    state['head'] = f'repair-{state["repairs"]}'
                return StepResult(True, output={'implementation': 'Dependency repair committed'})
            if step.step_id == 'review':
                return StepResult(True, output={
                    'review_decision': 'approved', 'review_commit': state['head'],
                })
            self.fail('Unexpected stage: ' + step.step_id)

        ctx.execute_step = execute
        with patch('orchestrator.workflows.validation._run', git):
            result = await workflow.get_step('validate').execute(ctx)
        return result, variables, steps, evidence, state

    async def test_setup_manifest_blocker_is_repaired_reviewed_and_checked(self):
        result, variables, steps, _, _ = await self.recover(setup_blocker='source_change')
        self.assertTrue(result.success, result.error)
        self.assertEqual(steps, ['validation-prepare', 'validation-repair', 'review',
                                 'validation-prepare', 'validation-qa'])
        self.assertEqual(result.output['validation_commit'], 'repair-1')
        self.assertEqual(variables['validation_repairs_used'], 1)

    async def test_repair_escalation_stops_for_scope_even_when_gate_fails(self):
        text = 'Failures are outside the approved scope.\nSCOPE_ESCALATION'
        gated = StepResult(False, output={
            'implementation': text, 'scope_suggestions': [],
            'scope_suggestions_error': 'The scope report did not include one structured task split'},
            error='UX gate: Implementation raised a scope decision')
        result, variables, steps, _, _ = await self.recover(qa_blocker='source_change', repair_result=gated)
        self.assertFalse(result.success)
        self.assertEqual(steps[-1], 'validation-repair')
        self.assertEqual(variables['validation_stop']['kind'], 'scope')
        self.assertEqual(variables['implementation'], text)
        self.assertIn('structured task split', variables['scope_suggestions_error'])

    def test_every_prompt_allowing_escalation_includes_split_instructions(self):
        from orchestrator.workflows.builtins import BUILTIN_WORKFLOWS
        from orchestrator.workflows.scope import SCOPE_PROPOSAL_INSTRUCTIONS
        from orchestrator.workflows.small_change import SMALL_CHANGE_INSTRUCTIONS
        from orchestrator.workflows.ux_contract import protocol
        repair = next(s for s in backend_feature_workflow().get_step('validate').sub_steps
                      if s.step_id == 'validation-repair')
        prompts = {
            'validation-repair': repair.message_template,
            'small-change': SMALL_CHANGE_INSTRUCTIONS,
            'scope-options': BUILTIN_WORKFLOWS['scope-options'].steps[0].message_template,
            'ux-applicability': protocol('applicability'),
        }
        for name, prompt in prompts.items():
            with self.subTest(prompt=name):
                self.assertIn(SCOPE_PROPOSAL_INSTRUCTIONS, prompt)

    async def test_qa_manifest_blocker_returns_to_source_repair(self):
        result, _, steps, _, _ = await self.recover(qa_blocker='source_change')
        self.assertTrue(result.success, result.error)
        self.assertEqual(steps, ['validation-prepare', 'validation-qa', 'validation-repair',
                                 'review', 'validation-prepare', 'validation-qa'])

    async def test_continue_keeps_diagnosis_but_requires_fresh_qa(self):
        result, variables, steps, evidence, state = await self.recover(
            setup_blocker='source_change', resume=True)
        self.assertTrue(result.success, result.error)
        self.assertIn('missing @types/node', evidence[0])
        self.assertIn('Missing declaration', evidence[0])
        self.assertEqual(state['qa'], 1)
        self.assertEqual(steps[-1], 'validation-qa')
        self.assertEqual(variables['validation_history'][0]['request_id'], 'continue-request')
        self.assertNotIn('validation_stop', variables)

    async def test_installation_only_blocker_retries_setup_without_source_edits(self):
        result, variables, steps, _, _ = await self.recover(qa_blocker='dependencies')
        self.assertFalse(result.success)
        self.assertEqual(steps, ['validation-prepare', 'validation-qa'] * 2)
        self.assertEqual(variables['validation_stop']['kind'], 'environment')
        self.assertEqual(variables['validation_environment_repairs_used'], 1)

    async def test_external_setup_restriction_does_not_authorize_source_repair(self):
        result, variables, steps, _, _ = await self.recover(setup_blocker='external')
        self.assertFalse(result.success)
        self.assertEqual(steps, ['validation-prepare'])
        self.assertEqual(variables['validation_stop']['kind'], 'environment')

    async def test_manifest_repairs_use_existing_three_round_limit(self):
        result, variables, steps, _, state = await self.recover(
            setup_blocker='source_change', persistent=True)
        self.assertFalse(result.success)
        self.assertEqual(state['repairs'], 3)
        self.assertEqual(steps.count('review'), 3)
        self.assertEqual(variables['validation_stop']['kind'], 'repair_limit')

    async def test_uncommitted_manifest_repair_cannot_reach_qa(self):
        result, variables, steps, _, _ = await self.recover(
            setup_blocker='source_change', commit_repair=False)
        self.assertFalse(result.success)
        self.assertEqual(variables['validation_stop']['kind'], 'no_progress')
        self.assertNotIn('review', steps)
        self.assertNotIn('validation-qa', steps)
