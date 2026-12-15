"""Routing and handoff contracts; no providers or live runtime access."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator.workflows.feedback import FEEDBACK_GRAPH, FEEDBACK_WORKFLOW, feedback_preamble, validate_routing
from orchestrator.workflows.graph import compile_graph, parse_graph
from orchestrator.workflows.feature_graph import FEATURE_GRAPH, FEATURE_WORKFLOW
from orchestrator.workflows.graph import routes
from orchestrator.roles.loader import load_all_roles
from builtin_graph_fixtures import migrated_workflows


def routing(mode='consultation', workflow='feature'):
    return dict(change_target='agents_workflows', workflow=workflow, ux_mode=mode,
                rationale='UX role instructions are the affected source; no page redesign.')


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profiles = load_all_roles(Path(__file__).resolve().parents[1] / 'roles')

    def test_incompatible_specialist_route_rejected(self):
        for workflow in ('small-change', 'backend-feature'):
            with self.assertRaises(ValueError):
                validate_routing(routing(workflow=workflow))

    def test_feedback_graph_guards_isolation_before_worktree(self):
        graph, errors = parse_graph(FEEDBACK_GRAPH)
        self.assertEqual(errors, [])
        profiles = self.profiles
        workflow = compile_graph(graph, profiles, preamble=feedback_preamble())
        self.assertEqual(workflow.name, FEEDBACK_WORKFLOW)
        self.assertEqual([s.step_id for s in workflow.steps[:3]], ['feedback-isolation', 'prepare-worktree', 'plan'])
        self.assertEqual(workflow.publication_policy, 'none')

    def test_recovery_finds_feedback_graph_review_route(self):
        from orchestrator.recovery_actions import refresh_review_source, review_route
        graph, _ = parse_graph(FEEDBACK_GRAPH)
        workflow = compile_graph(graph, self.profiles, preamble=feedback_preamble())
        review = review_route(workflow)
        self.assertEqual((review.step_id, review.reviews), ('review', ['implement']))
        ctx = SimpleNamespace(variables={'_graph': {'implement': {'summary': 'Built it', 'artifacts': {'commit': 'old'}},
                                                    'review': {'status': 'changes_requested'}}})
        refresh_review_source(ctx, review, 'Fixed the import', 'new')
        self.assertNotIn('review', ctx.variables['_graph'])
        self.assertEqual(ctx.variables['_graph']['implement']['artifacts']['commit'], 'new')
        self.assertIn('Fixed the import', ctx.variables['_graph']['implement']['summary'])

    def test_old_feedback_builtins_removed(self):
        self.assertFalse([name for name in migrated_workflows() if name.startswith('feedback-') and name != 'feedback-analysis'])

    def test_feature_is_a_cross_family_graph(self):
        self.assertNotIn(FEATURE_WORKFLOW, migrated_workflows())
        graph, errors = parse_graph(FEATURE_GRAPH)
        self.assertEqual(errors, [])
        workflow = compile_graph(graph, self.profiles)
        self.assertEqual(workflow.steps[0].step_id, 'prepare-worktree')
        self.assertEqual(workflow.publication_policy, 'none')
        review, checks = graph.node('review'), graph.node('checks')
        self.assertEqual(routes(graph, review), {'escalate': 'architect-consult', 'approved': 'checks',
                                                 'changes_requested': 'implement'})
        self.assertEqual(routes(graph, checks)['changes_requested'], 'implement')
        # Claude reviews what Codex plans and builds.
        self.assertEqual((graph.node('plan').profile, graph.node('implement').profile, review.profile),
                         ('architect', 'implementer', 'feature-reviewer'))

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
