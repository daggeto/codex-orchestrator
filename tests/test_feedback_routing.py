"""Routing and handoff contracts; no providers or live runtime access."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator.workflows.feedback import FEEDBACK_GRAPH, FEEDBACK_WORKFLOW, feedback_preamble, validate_routing
from orchestrator.workflows.graph import compile_graph, parse_graph
from orchestrator.workflows.feature import FeatureApplicabilityStep, UXPlanStep
from orchestrator.workflows.steps import AssignStep, StepResult
from orchestrator.workflows.builtins import BUILTIN_WORKFLOWS, feature_workflow


def routing(mode='consultation', workflow='feature'):
    return dict(change_target='agents_workflows', workflow=workflow, ux_mode=mode,
                rationale='UX role instructions are the affected source; no page redesign.')


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    def test_incompatible_specialist_route_rejected(self):
        for workflow in ('small-change', 'backend-feature'):
            with self.assertRaises(ValueError):
                validate_routing(routing(workflow=workflow))

    def test_feedback_graph_guards_isolation_before_worktree(self):
        graph, errors = parse_graph(FEEDBACK_GRAPH)
        self.assertEqual(errors, [])
        profiles = {node.profile: object() for node in graph.nodes}
        workflow = compile_graph(graph, profiles, preamble=feedback_preamble())
        self.assertEqual(workflow.name, FEEDBACK_WORKFLOW)
        self.assertEqual([s.step_id for s in workflow.steps[:3]], ['feedback-isolation', 'prepare-worktree', 'plan'])
        self.assertEqual(workflow.publication_policy, 'none')

    def test_recovery_finds_feedback_graph_review_route(self):
        from orchestrator.recovery_actions import refresh_review_source, review_route
        graph, _ = parse_graph(FEEDBACK_GRAPH)
        workflow = compile_graph(graph, {node.profile: object() for node in graph.nodes}, preamble=feedback_preamble())
        review = review_route(workflow)
        self.assertEqual((review.step_id, review.reviews), ('review', ['implement']))
        ctx = SimpleNamespace(variables={'_graph': {'implement': {'summary': 'Built it', 'artifacts': {'commit': 'old'}},
                                                    'review': {'status': 'changes_requested'}}})
        refresh_review_source(ctx, review, 'Fixed the import', 'new')
        self.assertNotIn('review', ctx.variables['_graph'])
        self.assertEqual(ctx.variables['_graph']['implement']['artifacts']['commit'], 'new')
        self.assertIn('Fixed the import', ctx.variables['_graph']['implement']['summary'])

    def test_old_feedback_builtins_removed(self):
        self.assertFalse([name for name in BUILTIN_WORKFLOWS if name.startswith('feedback-') and name != 'feedback-analysis'])

    async def test_approved_exemption_skips_ux_without_agent_call(self):
        step = feature_workflow().get_step('applicability')
        ctx = SimpleNamespace(variables={'routing': routing('none')})
        with patch.object(AssignStep, 'execute', new_callable=AsyncMock) as assign:
            result = await step.execute(ctx)
        assign.assert_not_called()
        self.assertEqual(result.next_step, 'plan')
        self.assertIn('UX exemption', result.output['ux_assessment'])

    async def test_consultation_does_not_request_interface_design(self):
        step = feature_workflow().get_step('ux-assess')
        ctx = SimpleNamespace(variables={'ux_mode': 'consultation'})
        messages = []
        async def execute(assignment, context):
            messages.append(assignment.message_template)
            return StepResult(True, {'ux_assessment': 'Focused prompt advice'})
        with patch.object(AssignStep, 'execute', execute):
            result = await step.execute(ctx)
        self.assertTrue(result.success)
        self.assertIn('Do not design application pages', messages[0])
        self.assertFalse(result.output['ux_final_required'])

    async def test_feedback_follows_historical_full_successor(self):
        import hashlib
        from orchestrator.api.feedback import FeedbackService
        original = dict(task_id='original', prompt='Approved agent improvement', status='failed')
        successor = dict(task_id='successor', prompt='Preserved scope', status='active', phase='Planning',
                         workspace_id='worktree', settings={'scope_origin': {'suggestion_id':
                         hashlib.sha256(('full-feature:' + original['prompt']).encode()).hexdigest()[:20]}})
        row = dict(feedback_id='feedback', status='implementation_failed', revision=3,
                   implementation_task_id='original', implementation_request={'idempotency_key': 'request'})
        store = SimpleNamespace(task=AsyncMock(return_value=original),
            rows=AsyncMock(side_effect=[[successor], []]),
            workspace_record=AsyncMock(return_value={'path': '/isolated'}),
            one=AsyncMock(side_effect=[row, None, row.copy()]), write=AsyncMock())
        service = FeedbackService(SimpleNamespace(store=store))
        result = await service._reconcile('feedback')
        self.assertEqual(result['implementation_task_id'], 'successor')
        self.assertEqual(result['implementation']['status'], 'active')
        # Preserve original submission identity for isolation and approval guards.
        self.assertEqual(store.write.call_args.args[1][1], 'original')
