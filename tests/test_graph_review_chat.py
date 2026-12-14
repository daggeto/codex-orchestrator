"""Approval discussion contracts, with no live agents or runtime data."""
import asyncio
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from orchestrator.tasks import Conflict, TaskService
from orchestrator.workflows.graph import (
    GraphNodeStep, ReviewChannel, compile_graph, parse_graph, instruction_context, normalise_questions, supporting_results, approval_summary,
)
from orchestrator.workflows.plan_approval import discussion_turn, parse_discussion_reply


def step():
    return GraphNodeStep('approval', graph='example', node={'kind': 'human', 'label': 'Direction approval',
        'instructions': 'Review the direction.\n\nDirection: {{plan.outputs.direction}}'},
        allowed=['approved', 'changes_requested'], table={'approved': 'build', 'changes_requested': 'plan'},
        upstream=['plan'], relations=[], author={'id': 'plan', 'label': 'Direction', 'role': 'architect', 'outputs': ['direction', 'questions']})


def context():
    agent = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(ok=True,
        full_text=json.dumps({'reply': 'Updated.', 'outputs': {'direction': 'New direction'}}))))
    ctx = SimpleNamespace(variables={'task_id': 'task', '_graph_visits': {'plan': 1}},
        persist=AsyncMock(), run_id='run', get_agent_for_role=lambda role: agent,
        acquire_thread=AsyncMock(return_value='author-thread'), persist_step_thread=AsyncMock(),
        store=SimpleNamespace(task_status=AsyncMock(), update_input_options=AsyncMock(),
            get_workflow_run=AsyncMock(return_value=None)))
    results = {'plan': {'summary': 'A direction.', 'outputs': {'direction': 'Original', 'questions': '1. Which colour?'}, 'questions': []}}
    ctx.variables['_graph'] = results
    return ctx, agent, results


class ReviewHelpersTests(unittest.TestCase):
    def test_every_shipped_review_has_the_rerun_author(self):
        from orchestrator.workflows.design_system import DESIGN_SYSTEM_GRAPH
        from orchestrator.workflows.feature_graph import FEATURE_GRAPH
        from orchestrator.workflows.feature_lite import FEATURE_LITE_GRAPH
        from orchestrator.workflows.feedback import FEEDBACK_GRAPH
        cases = [(DESIGN_SYSTEM_GRAPH, {'direction-approval': 'discover', 'acceptance': 'build-foundation'}),
                 (FEATURE_GRAPH, {'plan-approval': 'plan', 'acceptance': 'implement'}),
                 (FEATURE_LITE_GRAPH, {'plan-approval': 'plan', 'acceptance': 'implement'}),
                 (FEEDBACK_GRAPH, {'human-review': 'implement'})]
        for definition, authors in cases:
            with self.subTest(workflow=definition['name']):
                graph, errors = parse_graph(definition)
                self.assertEqual(errors, [])
                workflow = compile_graph(graph, {node.profile: SimpleNamespace(backend='codex') for node in graph.nodes if node.profile})
                for human, author in authors.items():
                    self.assertEqual(workflow.get_step(human).author['id'], author)

    def test_questions_merge_split_dedupe_and_empty(self):
        result = {'questions': ['Which colour?', 'none.'], 'outputs': {'questions': '1. Which colour?\n2) Which size?\n- No questions'}}
        self.assertEqual(normalise_questions(result), [{'id': 'q1', 'text': 'Which colour?'}, {'id': 'q2', 'text': 'Which size?'}])
        self.assertEqual(normalise_questions({'outputs': {'questions': 'N/A'}}), [])

    def test_instructions_exclude_upstream_output(self):
        context_line, instructions = instruction_context('Review this.\n\n{{plan.outputs.direction}}\n\nCheckout: {{cwd}}',
            {'cwd': '/task'}, {'plan': {'outputs': {'direction': 'Agent text'}}})
        self.assertEqual(context_line, 'Review this.')
        self.assertEqual(instructions, 'Review this.\n\nCheckout: /task')
        self.assertNotIn('Agent text', instructions)

    def test_multiline_questions_keep_their_body(self):
        question = 'Which command?\n```sh\nmake help\n```'
        self.assertEqual(normalise_questions({'questions': [question, 'No open questions.']}),
                         [{'id': 'q1', 'text': question}])

    def test_instruction_context_removes_result_paragraph_labels(self):
        self.assertEqual(instruction_context('Review this.\nKeep the scope.\n\nDirection: {{plan.outputs.direction}}',
            {}, {'plan': {'outputs': {'direction': 'Agent text'}}}),
            ('Review this.\nKeep the scope.', 'Review this.\nKeep the scope.'))

    def test_supporting_results_select_references_and_fall_back_to_summary(self):
        nodes = [{'id': 'plan'}, {'id': 'advice'}]
        results = {'plan': {'outputs': {'direction': 'Chosen', 'private': 'Other'}},
                   'advice': {'summary': 'Summary only'}}
        self.assertEqual(supporting_results(nodes, '{{plan.outputs.direction}}', results),
                         [{'id': 'plan', 'markdown': '## Direction\n\nChosen'},
                          {'id': 'advice', 'markdown': 'Summary only'}])

    def test_changes_requested_summary_preserves_author_context(self):
        state = {'revision': 2, 'author': {'label': 'Direction', 'role': 'architect'},
                 'questions': [{'id': 'q1', 'text': 'Which colour?'}], 'answers': {'q1': 'Blue'},
                 'messages': [{'role': 'developer', 'text': 'Keep the layout'}]}
        self.assertEqual(approval_summary('changes_requested', 'Revise the colours.', state),
            'Revise the colours.\n\nAnswers to Direction (architect):\n1. Which colour?\nAnswer: Blue'
            '\n\nDiscussion with Direction (architect):\nYou: Keep the layout')

    def test_discussion_parser(self):
        self.assertEqual(parse_discussion_reply('Text\n```json\n{"reply":"Yes", "outputs":null}\n```')['reply'], 'Yes')
        self.assertEqual(parse_discussion_reply('Text {"reply":"Yes"} end')['reply'], 'Yes')
        with self.assertRaises(ValueError):
            parse_discussion_reply('{"reply":false}')


class ReviewCycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_reply_revision_and_same_author_thread(self):
        ctx, agent, results = context()
        review = step()
        state = review._review_state(ctx, results)
        state['messages'].append({'role': 'developer', 'text': 'Change direction'})
        channel = ReviewChannel(ctx, 'approval', state, [state])
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='same')):
            await review._discuss(ctx, state, channel, {})
        self.assertEqual(state['revision'], 2)
        self.assertEqual(state['revisions'][-1]['outputs']['direction'], 'New direction')
        self.assertEqual(state['messages'][-1]['revision'], 2)
        self.assertEqual(state['status'], 'waiting')
        ctx.acquire_thread.assert_awaited_once_with(agent, 'graph:plan', cwd=None)
        ctx.persist_step_thread.assert_not_awaited()
        self.assertIn('Do not edit repository files', agent.send_message.call_args.args[1])

    async def test_revised_questions_keep_existing_answer_identity(self):
        ctx, agent, results = context()
        agent.send_message.return_value.full_text = json.dumps({'reply': 'Updated questions',
            'outputs': {'questions': '1. Which size?\n2. Which colour?'}})
        review = step()
        state = review._review_state(ctx, results)
        state['answers']['q1'] = 'Blue'
        state['messages'].append({'role': 'developer', 'text': 'Add a size question'})
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='same')):
            await review._discuss(ctx, state, ReviewChannel(ctx, 'approval', state, [state]), {})
        self.assertEqual(state['questions'], [{'id': 'q2', 'text': 'Which size?'}, {'id': 'q1', 'text': 'Which colour?'}])
        self.assertEqual(state['answers']['q1'], 'Blue')

    async def test_revision_updates_summary_without_forwarding_metadata(self):
        ctx, agent, results = context()
        agent.send_message.return_value.full_text = json.dumps({'reply': 'Revised.', 'outputs': {
            'direction': 'New direction', 'plan_summary': 'A revised direction.'}})
        review = step()
        state = review._review_state(ctx, results)
        state['messages'].append({'role': 'developer', 'text': 'Revise'})
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='same')):
            await review._discuss(ctx, state, ReviewChannel(ctx, 'approval', state, [state]), {})
        self.assertIsNone(state['error'])
        self.assertEqual(state['summary'], 'A revised direction.')
        self.assertEqual(state['revision'], 2)
        self.assertEqual(state['revisions'][-1]['outputs']['direction'], 'New direction')
        self.assertNotIn('plan_summary', state['revisions'][-1]['outputs'])
        self.assertNotIn('A revised direction.', state['revisions'][-1]['markdown'])

    async def test_summary_only_revision_is_revision_bound(self):
        ctx, agent, results = context()
        agent.send_message.return_value.full_text = json.dumps({'reply': 'Clarified.',
            'outputs': {'plan_summary': 'Clearer summary.'}})
        review = step()
        state = review._review_state(ctx, results)
        original = copy.deepcopy(state['revisions'][-1]['outputs'])
        state['messages'].append({'role': 'developer', 'text': 'Clarify the summary'})
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='same')):
            await review._discuss(ctx, state, ReviewChannel(ctx, 'approval', state, [state]), {})
        self.assertEqual(state['revision'], 2)
        self.assertEqual(state['summary'], 'Clearer summary.')
        self.assertEqual(state['revisions'][-1]['outputs'], original)

    async def test_reply_without_revision(self):
        ctx, agent, results = context()
        agent.send_message.return_value.full_text = '{"reply":"Here is why.","outputs":null}'
        review = step()
        state = review._review_state(ctx, results)
        state['messages'].append({'role': 'developer', 'text': 'Why?'})
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='same')):
            await review._discuss(ctx, state, ReviewChannel(ctx, 'approval', state, [state]), {})
        self.assertEqual(state['revision'], 1)
        self.assertEqual(state['messages'][-1]['text'], 'Here is why.')

    async def test_failed_or_mutating_turn_keeps_approval_pending(self):
        for failure in ('agent', 'snapshot'):
            ctx, agent, results = context()
            review = step()
            state = review._review_state(ctx, results)
            state['messages'].append({'role': 'developer', 'text': 'Explain'})
            if failure == 'agent':
                agent.send_message.return_value = SimpleNamespace(ok=False, error='Unavailable', full_text='')
            snapshots = ['before', 'after'] if failure == 'snapshot' else ['same', 'same']
            with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(side_effect=snapshots)):
                await review._discuss(ctx, state, ReviewChannel(ctx, 'approval', state, [state]), {})
            self.assertEqual(state['status'], 'waiting')
            self.assertEqual(state['revision'], 1)
            self.assertIn('Checkout changed' if failure == 'snapshot' else 'Unavailable', state['error'])
            self.assertEqual(len(state['messages']), 1)
            ctx.persist.assert_awaited()

    async def test_snapshot_helper_rejects_checkout_changes(self):
        ctx, agent, _ = context()
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(side_effect=['before', 'after'])):
            with self.assertRaisesRegex(ValueError, 'Checkout changed'):
                await discussion_turn(ctx, agent, 'thread', 'Discuss')

    async def test_restart_restores_message_and_marks_inflight_turn(self):
        ctx, _, results = context()
        review = step()
        state = review._review_state(ctx, results)
        state.update(status='replying')
        state['messages'].append({'role': 'developer', 'text': 'Saved message'})
        ctx.variables['_graph_approvals'] = {'approval': copy.deepcopy(state)}
        restored = review._review_state(ctx, results)
        self.assertEqual(restored['id'], state['id'])
        self.assertEqual(restored['messages'], state['messages'])
        self.assertEqual(restored['status'], 'waiting')
        self.assertIn('send it again', restored['error'])
        ctx.variables['_graph_visits']['plan'] = 2
        self.assertNotEqual(review._review_state(ctx, results)['id'], state['id'])

    async def test_pending_channel_then_approve_forwards_latest_outputs_and_discussion(self):
        ctx, _, results = context()
        review = step()
        waiting = asyncio.Event()
        decision = asyncio.get_running_loop().create_future()
        captured = {}
        async def request_input(*args, **kwargs):
            captured.update(kwargs)
            waiting.set()
            return await decision
        ctx.registry = SimpleNamespace(task_service=SimpleNamespace(request_input=request_input))
        job = asyncio.create_task(review._human(ctx, results))
        await asyncio.wait_for(waiting.wait(), 2)
        channel = captured['channel']
        self.assertEqual(captured['kind'], 'review')
        state = channel.state
        state['messages'].append({'role': 'developer', 'text': 'Please revise'})
        state['status'] = 'replying'
        with patch('orchestrator.workflows.plan_approval.task_snapshot', AsyncMock(return_value='same')):
            channel.queue.put_nowait({'action': 'chat'})
            # Persist is the observable completion signal, without polling loops.
            finished = asyncio.Event()
            ctx.persist.side_effect = lambda: finished.set()
            await asyncio.wait_for(finished.wait(), 2)
        self.assertFalse(job.done())
        self.assertEqual(state['revision'], 2)
        decision.set_result({'decision': 'approved', 'message': '', 'answers': [{'id': 'q1', 'answer': 'Blue'}]})
        result = await job
        self.assertEqual(result.next_step, 'build')
        self.assertEqual(result.output['_graph']['plan']['outputs']['direction'], 'New direction')
        summary = result.output['approval_summary']
        self.assertIn('Approved revision 2', summary)
        self.assertIn('Answer: Blue', summary)
        self.assertIn('You: Please revise', summary)
        self.assertIn('architect: Updated.', summary)
        self.assertNotIn('approval', result.output['_graph_approvals'])

    async def test_request_changes_keeps_route_and_transcript(self):
        ctx, _, results = context()
        review = step()
        state = review._review_state(ctx, results)
        state['messages'].append({'role': 'assistant', 'text': 'Discussed'})
        ctx.variables['_graph_approvals'] = {'approval': state}
        ctx.registry = SimpleNamespace(task_service=SimpleNamespace(request_input=AsyncMock(return_value='Please change it')))
        result = await review._human(ctx, results)
        self.assertEqual(result.next_step, 'plan')
        self.assertIn('architect: Discussed', result.output['approval_summary'])


class ReviewActionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        ctx, _, results = context()
        self.state = step()._review_state(ctx, results)
        self.channel = ReviewChannel(ctx, 'approval', self.state, [self.state])
        self.channel.request_id = 'request'
        store = SimpleNamespace(one=AsyncMock(return_value={'status': 'pending', 'task_id': 'task'}),
            task=AsyncMock(return_value={'status': 'waiting_input', 'archived_at': None, 'workspace_id': 'workspace'}),
            workspace_record=AsyncMock(return_value={'status': 'active'}))
        self.service = TaskService(SimpleNamespace(store=store))
        self.service.review_channels['request'] = self.channel
        self.service.input_waiters['request'] = asyncio.get_running_loop().create_future()
        self.data = {'action': 'chat', 'message': 'Why?', 'approval_id': self.state['id'], 'revision': 1, 'idempotency_key': 'key'}

    async def test_exact_duplicate_accepted_once_even_while_replying(self):
        await self.service.review_action('request', self.data)
        await self.service.review_action('request', dict(self.data))
        self.assertEqual(len(self.state['messages']), 1)
        self.assertEqual(self.channel.queue.qsize(), 1)
        with self.assertRaises(Conflict):
            await self.service.review_action('request', {**self.data, 'message': 'Different'})

    async def test_failed_action_save_rolls_back_before_same_key_retry(self):
        for kind in ('chat', 'answers'):
            with self.subTest(kind=kind):
                await self.asyncSetUp()
                data = {**self.data, 'action': kind}
                if kind == 'answers':
                    data['answers'] = [{'id': 'q1', 'answer': 'Blue'}]
                before = copy.deepcopy(self.state)
                self.channel.ctx.persist.side_effect = [OSError('Save failed'), None, None]
                with self.assertRaisesRegex(OSError, 'Save failed'):
                    await self.service.review_action('request', data)
                self.assertEqual(self.state, before)
                self.assertIs(self.channel.options[-1], self.state)
                self.assertIs(self.channel.ctx.variables['_graph_approvals']['approval'], self.state)
                self.assertTrue(self.channel.queue.empty())
                self.service._review_revision(self.state, data)
                await self.service.review_action('request', data)
                await self.service.review_action('request', dict(data))
                self.assertEqual(self.channel.queue.qsize(), 1)
                self.assertEqual(len(self.state['messages']), 1)

    async def test_options_failure_compensates_saved_checkpoint(self):
        saved = []
        async def checkpoint():
            saved.append(copy.deepcopy(self.state))
        self.channel.ctx.persist.side_effect = checkpoint
        self.channel.ctx.store.update_input_options.side_effect = [OSError('Options failed'), None, None]
        before = copy.deepcopy(self.state)
        with self.assertRaisesRegex(OSError, 'Options failed'):
            await self.service.review_action('request', self.data)
        self.assertEqual(saved[0]['status'], 'replying')
        self.assertEqual(saved[-1], before)
        self.assertEqual(self.state, before)
        self.assertTrue(self.channel.queue.empty())
        await self.service.review_action('request', self.data)
        self.assertEqual(self.channel.queue.qsize(), 1)

    async def test_cancellation_restores_unqueued_action(self):
        before = copy.deepcopy(self.state)
        self.channel.ctx.persist.side_effect = [asyncio.CancelledError(), None]
        with self.assertRaises(asyncio.CancelledError):
            await self.service.review_action('request', self.data)
        self.assertEqual(self.state, before)
        self.assertTrue(self.channel.queue.empty())

    async def test_persistent_save_failure_does_not_poison_live_approval(self):
        before = copy.deepcopy(self.state)
        self.channel.ctx.persist.side_effect = OSError('Storage unavailable')
        with self.assertRaisesRegex(OSError, 'Storage unavailable'):
            await self.service.review_action('request', self.data)
        self.assertEqual(self.state, before)
        self.assertTrue(self.channel.queue.empty())
        self.service._review_revision(self.state, self.data)
        self.channel.ctx.persist.side_effect = None
        await self.service.review_action('request', self.data)
        self.assertEqual(self.channel.queue.qsize(), 1)

    async def test_stale_and_replying_actions_preserve_state(self):
        self.state['revision'] = 2
        with self.assertRaisesRegex(Conflict, 'revision 1 to 2') as caught:
            await self.service.review_action('request', self.data)
        self.assertEqual(caught.exception.details, {'revision': 2})
        self.assertEqual(self.state['messages'], [])
        self.state.update(revision=1, status='replying')
        with self.assertRaisesRegex(Conflict, 'still replying'):
            await self.service.review_action('request', self.data)

    async def test_answers_are_saved_and_sent_as_a_message(self):
        await self.service.review_action('request', {**self.data, 'action': 'answers', 'answers': [{'id': 'q1', 'answer': 'Blue'}]})
        self.assertEqual(self.state['answers'], {'q1': 'Blue'})
        self.assertIn('Which colour?', self.state['messages'][-1]['text'])
        self.assertIn('Blue', self.state['messages'][-1]['text'])

    async def test_decision_revision_guard(self):
        self.state['revision'] = 2
        with self.assertRaises(Conflict):
            self.service._review_revision(self.state, self.data)
        self.service._review_revision(self.state, {**self.data, 'revision': 2})

    async def test_inactive_channel_rejects_submission(self):
        self.service.input_waiters['request'].set_result('approved')
        with self.assertRaisesRegex(Conflict, 'no longer active'):
            await self.service.review_action('request', self.data)
