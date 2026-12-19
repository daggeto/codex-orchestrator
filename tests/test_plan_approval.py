"""Approval state transitions without real agents or repository mutations."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from builtin_graph_fixtures import specialist_steps_fixture
from builtin_graph_fixtures import reviewer_cycle_fixture
from orchestrator.workflows.builtins import small_change_workflow
from orchestrator.workflows.plan_approval import PlanApprovalStep


class PlanApprovalTests(unittest.IsolatedAsyncioTestCase):
    def context(self):
        return SimpleNamespace(registry=SimpleNamespace(workflow_recovery=None), variables={'task_description': 'Use a design system', 'ux_assessment': 'UX criteria', 'plan': '# Plan\nUse components'})

    async def execute(self, ctx):
        step = specialist_steps_fixture().get_step('plan-approval')
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='head')), \
             patch('orchestrator.recovery.checkout_evidence', AsyncMock(return_value={'head': 'head'})):
            result = await step.execute(ctx)
        ctx.variables.update(result.output)
        return result

    async def test_wait_and_exact_revision_approval(self):
        ctx = self.context()
        result = await self.execute(ctx)
        self.assertEqual(result.pause_reason, 'waiting_for_plan_approval')
        self.assertNotIn('approved_plan', ctx.variables)
        plan = ctx.variables['plan_approval']
        ctx.variables['_plan_action'] = {'action': 'approve'}
        result = await self.execute(ctx)
        self.assertEqual(result.next_step, 'implement')
        self.assertEqual(result.output['approved_plan'], plan['markdown'])
        self.assertEqual(plan['revision'], result.output['plan_approval']['approved_revision'])

    async def test_reroute_invalidates_approval_and_retains_feedback(self):
        ctx = self.context()
        await self.execute(ctx)
        ctx.variables['_plan_action'] = {'action': 'send_back', 'target': 'ux-assess', 'message': 'Use real components'}
        result = await self.execute(ctx)
        self.assertEqual(result.next_step, 'ux-assess')
        self.assertEqual(result.output['approved_plan'], '')
        self.assertIn('Use real components', result.output['planning_feedback'])
        result = await self.execute(ctx)
        self.assertEqual(result.pause_reason, 'waiting_for_plan_approval')
        self.assertEqual(ctx.variables['plan_approval']['revision'], 2)

    async def test_changed_checkout_blocks_approval(self):
        ctx = self.context()
        await self.execute(ctx)
        ctx.variables['plan_approval']['snapshot'] = 'older-head'
        ctx.variables['_plan_action'] = {'action': 'approve'}
        result = await self.execute(ctx)
        self.assertEqual(result.pause_reason, 'waiting_for_plan_approval')
        self.assertNotIn('approved_plan', result.output)
        self.assertIn('Checkout changed', result.output['plan_approval']['error'])

    def test_specialist_approval_fixture_and_generic_role_discovery(self):
        self.assertIsNone(small_change_workflow().get_step('plan-approval'))
        self.assertIsNone(reviewer_cycle_fixture().get_step('plan-approval'))
        workflow = specialist_steps_fixture()
        step = workflow.get_step('plan-approval')
        self.assertIsInstance(step, PlanApprovalStep)
        self.assertIn(step.author_role, workflow.required_roles)

    async def test_generic_workflow_has_no_ux_or_architect_assumptions(self):
        from orchestrator.workflows.engine import Workflow
        from orchestrator.workflows.steps import Step
        class Placeholder(Step):
            async def execute(self, ctx):
                raise AssertionError('Not executed')
        step = PlanApprovalStep('accept', author_role='researcher', sources=['proposal'],
                                targets={'research': 'Research'}, next_step='build')
        workflow = Workflow('custom', steps=[Placeholder('research'), step, Placeholder('build')])
        self.assertEqual(workflow.required_roles, ['researcher'])
        ctx = SimpleNamespace(variables={'proposal': '# Research proposal'})
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='head')), \
             patch('orchestrator.recovery.checkout_evidence', AsyncMock(return_value={'head': 'head'})):
            result = await step.execute(ctx)
        self.assertEqual(result.output['plan_approval']['targets'], {'research': 'Research'})
        self.assertEqual(result.pause_reason, 'waiting_for_plan_approval')

    async def test_malformed_chat_does_not_replace_draft(self):
        ctx = self.context()
        await self.execute(ctx)
        original = ctx.variables['plan_approval']['markdown']
        agent = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(ok=True, full_text='not JSON')))
        ctx.get_agent_for_role = lambda role: agent
        ctx.acquire_thread = AsyncMock(return_value='thread')
        ctx.persist_step_thread = AsyncMock()
        ctx.variables['_plan_action'] = {'action': 'chat'}
        result = await self.execute(ctx)
        self.assertEqual(result.output['plan_approval']['markdown'], original)
        self.assertTrue(result.output['plan_approval']['error'])
        self.assertNotIn('approved_plan', result.output)


class UXApprovalContractTests(unittest.TestCase):
    def test_incomplete_developer_draft_is_retained_but_cannot_be_approved(self):
        from orchestrator.workflows.plan_approval import revise
        from orchestrator.workflows.ux_contract import validate_approval
        state = {'revision': 0, 'markdown': '', 'revisions': []}
        revise(state, '# Developer draft\nKeep the recovery button visible.', 'developer')
        variables = {'_ux_policy_version': 1, 'plan_approval': state}
        with self.assertRaisesRegex(ValueError, 'Missing or unsupported UX evidence'):
            validate_approval(variables)
        self.assertIn('Keep the recovery button visible.', state['markdown'])
        self.assertEqual(state['revision'], 1)

    def test_revising_a_plan_invalidates_its_ux_approval_binding(self):
        from orchestrator.workflows.plan_approval import revise
        state = {'revision': 3, 'markdown': 'Old plan', 'revisions': [],
                 'ux_plan_id': 'previous-artifact', 'approved_revision': 3}
        revise(state, 'Changed plan', 'developer')
        self.assertEqual(state['revision'], 4)
        self.assertNotIn('ux_plan_id', state)
        self.assertNotIn('approved_revision', state)
