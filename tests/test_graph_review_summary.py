"""Graph approval summaries stay outside the technical handoff; no live runtime."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from orchestrator.api.workflow_progress import presentation
from orchestrator.roles.loader import RoleConfig
from orchestrator.state.models import OwnershipStore
from orchestrator.workflows.graph import (
    Edge, GraphDef, GraphNodeStep, Node, WAITING_FOR_HUMAN,
    WAITING_FOR_HUMAN_PHASE, compile_graph, preview_graph, review_sources, render_template,
)
from orchestrator.workflows.plan_approval import PLAN_SUMMARY_FORMAT


def graph():
    return GraphDef('prototype', entry='plan', prepare_worktree=False, nodes=[
        Node('plan', label='Planning', profile='architect', instructions='Prepare a complete plan.', outputs=['build_plan']),
        Node('review', label='Plan approval', kind='human', instructions='Review {{plan.outputs.build_plan}}'),
        Node('build', label='Implementation', profile='implementer', instructions='Implement the reviewed plan.'),
        Node('question', kind='human', instructions='What next?'),
    ], edges=[Edge('plan', 'review', 'review'), Edge('review', 'build'), Edge('build', 'question')])


def context(summary=True):
    outputs = {'build_plan': '  Full technical plan\nwith exact bytes.\n'}
    if summary:
        outputs['plan_summary'] = '## What changes for you\nA simpler task page.'
    text = '```orchestrator-result\n' + json.dumps({'status': 'done', 'summary': 'Plan ready', 'outputs': outputs}) + '\n```'
    agent = SimpleNamespace(role=RoleConfig(name='architect', sandbox='read-only'),
                            send_message=AsyncMock(return_value=SimpleNamespace(ok=True, full_text=text, token_usage={})))
    ctx = SimpleNamespace(variables={}, get_agent_for_role=lambda role: agent,
                          acquire_thread=AsyncMock(return_value='thread'), persist_step_thread=AsyncMock(),
                          registry=SimpleNamespace(task_service=SimpleNamespace(request_input=AsyncMock(return_value='approve'))),
                          run_id='run', persist=AsyncMock(), store=SimpleNamespace(get_workflow_run=AsyncMock(return_value=None)))
    return ctx, agent


class GraphSummaryTests(unittest.IsolatedAsyncioTestCase):
    def test_review_sources_and_preview(self):
        definition = graph()
        self.assertEqual(review_sources(definition), {'plan'})
        preview = preview_graph(definition, {})
        self.assertIn(PLAN_SUMMARY_FORMAT.strip(), preview[0]['message'])
        self.assertIn('"plan_summary"', preview[0]['message'])
        self.assertNotIn('Plain-language summary:', preview[2]['message'])

    async def test_summary_does_not_change_results_templates_or_downstream_context(self):
        workflow = compile_graph(graph(), {'architect': object(), 'implementer': object()})
        ctx, agent = context()
        plain, _ = context(False)
        enabled = await workflow.get_step('plan').execute(ctx)
        step = workflow.get_step('plan')
        baseline = GraphNodeStep('plan', graph='prototype', node=step.node, allowed=step.allowed,
                                 table=step.table, upstream=step.upstream, relations=step.relations)
        unchanged = await baseline.execute(plain)
        self.assertTrue(enabled.success)
        self.assertEqual(enabled.output['_graph'], unchanged.output['_graph'])
        self.assertEqual(enabled.output['plan_summary'], unchanged.output['plan_summary'])
        self.assertEqual(enabled.output['_graph']['plan']['outputs'], {'build_plan': '  Full technical plan\nwith exact bytes.\n'})
        self.assertIn(PLAN_SUMMARY_FORMAT.strip(), agent.send_message.call_args.args[1])
        self.assertIn('"plan_summary"', agent.send_message.call_args.args[1])
        ctx.variables.update(enabled.output)
        plain.variables.update(unchanged.output)
        downstream = workflow.get_step('build')
        self.assertEqual(downstream._context(ctx, ctx.variables['_graph']), downstream._context(plain, plain.variables['_graph']))
        self.assertEqual(ctx.variables['_graph_summaries']['plan']['label'], 'Planning')
        await workflow.get_step('review').execute(ctx)
        await workflow.get_step('review').execute(plain)
        request = ctx.registry.task_service.request_input.call_args
        self.assertEqual(request.args, plain.registry.task_service.request_input.call_args.args)
        self.assertEqual(render_template('{{plan.outputs.build_plan}}', ctx.variables, ctx.variables['_graph']),
                         render_template('{{plan.outputs.build_plan}}', plain.variables, plain.variables['_graph']))
        self.assertEqual(downstream._context(ctx, ctx.variables['_graph']),
                         downstream._context(plain, plain.variables['_graph']))

        self.assertEqual(request.kwargs['kind'], 'review')
        self.assertEqual(request.kwargs['options'][0], {'type': 'plan_summary', 'node': 'plan', 'label': 'Planning', 'summary': '## What changes for you\nA simpler task page.'})
        review = request.kwargs['options'][1]
        self.assertEqual(review['type'], 'review_state')
        self.assertEqual(review['author'], {'step': 'plan', 'label': 'Planning', 'role': 'architect'})
        self.assertEqual(review['revisions'][0]['outputs'], {'build_plan': '  Full technical plan\nwith exact bytes.\n'})

    async def test_missing_summary_is_optional_and_removes_stale_revision(self):
        workflow = compile_graph(graph(), {'architect': object(), 'implementer': object()})
        ctx, agent = context(False)
        ctx.variables['_graph_summaries'] = {'plan': {'label': 'Old', 'summary': 'Stale'}}
        result = await workflow.get_step('plan').execute(ctx)
        self.assertTrue(result.success)
        self.assertEqual(result.output['_graph_summaries'], {})
        self.assertEqual(agent.send_message.await_count, 1)

    async def test_declared_summary_is_preserved(self):
        definition = graph()
        definition.nodes[0].outputs.append('plan_summary')
        workflow = compile_graph(definition, {'architect': object(), 'implementer': object()})
        ctx, _ = context()
        result = await workflow.get_step('plan').execute(ctx)
        self.assertIn('plan_summary', result.output['_graph']['plan']['outputs'])

    async def test_progress_waits_and_routes(self):
        definition = compile_graph(graph(), {'architect': object(), 'implementer': object()})
        orch = SimpleNamespace(workflows={definition.name: definition}, store=SimpleNamespace(rows=AsyncMock(return_value=[])))
        for state, status in [({WAITING_FOR_HUMAN: 'review'}, 'active'),
                              ({'phase': WAITING_FOR_HUMAN_PHASE}, 'active'), ({}, 'waiting_input')]:
            with self.subTest(state=state, status=status):
                result = await presentation(orch, {'kind': 'workflow', 'task_id': 'task', 'status': status},
                    {'workflow_name': 'prototype', 'run_id': 'run', 'status': 'active', 'state': {'current_step': 'review', **state}}, [], [])
                review = result['steps'][1]
                self.assertEqual(review['status'], 'waiting_input')
                self.assertTrue(review['current'])
                self.assertEqual(review['routes'], {'approved': 'Implementation', 'changes_requested': 'Planning'})
                self.assertIsNone(result['steps'][-1]['routes']['done'])

    async def test_stopped_runs_override_stale_wait_markers(self):
        definition = compile_graph(graph(), {'architect': object(), 'implementer': object()})
        orch = SimpleNamespace(workflows={definition.name: definition}, store=SimpleNamespace(rows=AsyncMock(return_value=[])))
        for run_status in ['failed', 'interrupted', 'cancelled', 'paused']:
            for marker in [{WAITING_FOR_HUMAN: 'review'}, {'phase': WAITING_FOR_HUMAN_PHASE},
                           {'phase': 'waiting_for_plan_approval'}]:
                with self.subTest(run_status=run_status, marker=marker):
                    result = await presentation(orch,
                        {'kind': 'workflow', 'task_id': 'task', 'status': run_status},
                        {'workflow_name': 'prototype', 'run_id': 'run', 'status': run_status,
                         'state': {'current_step': 'review', **marker}}, [], [])
                    self.assertEqual(result['steps'][1]['status'], run_status)

    async def test_paused_actual_approval_remains_waiting_but_terminal_run_does_not(self):
        definition = compile_graph(graph(), {'architect': object(), 'implementer': object()})
        orch = SimpleNamespace(workflows={definition.name: definition}, store=SimpleNamespace(rows=AsyncMock(return_value=[])))
        for run_status in ['paused', 'failed', 'interrupted', 'cancelled']:
            with self.subTest(run_status=run_status):
                result = await presentation(orch,
                    {'kind': 'workflow', 'task_id': 'task', 'status': 'waiting_input'},
                    {'workflow_name': 'prototype', 'run_id': 'run', 'status': run_status,
                     'state': {'current_step': 'review', 'phase': 'waiting_for_plan_approval'}}, [], [])
                self.assertEqual(result['steps'][1]['status'],
                                 'waiting_input' if run_status == 'paused' else run_status)

    async def test_kind_aware_input_phase(self):
        for kind in ['review', 'approval', 'text']:
            store = SimpleNamespace(write=AsyncMock(), task_status=AsyncMock())
            await OwnershipStore.create_input(store, 'request', 'task', 'Prompt', kind=kind)
            self.assertEqual(store.task_status.call_args.args[2], 'Waiting for your input' if kind == 'text' else 'Approval needed')
