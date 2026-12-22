"""The short failure account shown on the task page: bounded, optional and never authoritative."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from orchestrator.roles.loader import RoleConfig
from orchestrator.failure_brief import normalize_brief
from orchestrator.recovery import WorkflowRecovery


class NormalizeBriefTests(unittest.TestCase):
    def test_keeps_bounded_plain_items_and_known_values(self):
        brief = normalize_brief({
            'headline': '  Review stopped\n again ',
            'causes': [{'title': 'Playwright is missing', 'detail': 'x' * 400}, {'detail': 'no title'}, 'Two states were not checked', 7],
            'steps': [{'title': 'Install it', 'action': 'terminal'}, {'title': 'Odd', 'action': 'delete everything'}],
            'restart_from': 'capture',
        }, ['capture', 'review'])
        self.assertEqual('Review stopped again', brief['headline'])
        self.assertEqual(['Playwright is missing', 'Two states were not checked'], [c['title'] for c in brief['causes']])
        self.assertEqual(320, len(brief['causes'][0]['detail']))
        self.assertEqual(['terminal', None], [s['action'] for s in brief['steps']])
        self.assertEqual('capture', brief['restart_from'])

    def test_drops_unusable_briefs_and_unknown_steps(self):
        for value in (None, 'text', [], {}, {'causes': []}, {'causes': [{'title': ' '}]}, {'causes': 'nope'}):
            self.assertIsNone(normalize_brief(value))
        self.assertIsNone(normalize_brief({'causes': ['A'], 'restart_from': 'prepare'}, ['capture'])['restart_from'])
        self.assertIsNone(normalize_brief({'causes': ['A'], 'restart_from': ['capture']}, ['capture'])['restart_from'])
        self.assertEqual(4, len(normalize_brief({'causes': list('abcdef')})['causes']))


class AssessmentBriefTests(unittest.IsolatedAsyncioTestCase):
    async def assess(self, answer):
        agent = SimpleNamespace(agent_id='a', start_thread=AsyncMock(return_value=SimpleNamespace(thread_id='t')),
            send_message=AsyncMock(return_value=SimpleNamespace(ok=True, full_text=json.dumps(answer), error=None)))
        store = SimpleNamespace(one=AsyncMock(return_value=None), write=AsyncMock(), save_thread=AsyncMock(),
            get_workflow_run=AsyncMock(return_value=SimpleNamespace(workflow_name='feature')))
        workflow = SimpleNamespace(steps=[SimpleNamespace(step_id=i) for i in ('prepare', 'capture', 'review')])
        orch = SimpleNamespace(store=store, bus=SimpleNamespace(publish=AsyncMock()), workflows={'feature': workflow},
            roles={'workflow-assistant': RoleConfig(name='workflow-assistant')},
            registry=SimpleNamespace(create_agent=AsyncMock(return_value=agent), start_agent=AsyncMock(), stop_agent=AsyncMock()))
        recovery = WorkflowRecovery(orch)
        recovery.skill_instructions = lambda *args: ''
        ctx = SimpleNamespace(run_id='run', variables={'task_id': 'task', 'cwd': '/tmp'})
        result = await recovery.assess(ctx, 'review', 'Review stopped', {'boundary': 'step_failure'}, allow_repair=True)
        return result, agent.send_message.await_args.args[1]

    async def test_saves_the_brief_and_offers_only_restartable_steps(self):
        answer = {'decision': 'input', 'summary': 'Long evidence', 'next_action': 'Fix it',
                  'brief': {'headline': 'Review stopped', 'causes': [{'title': 'A'}], 'restart_from': 'capture'}}
        result, prompt = await self.assess(answer)
        self.assertEqual('capture', result['brief']['restart_from'])
        self.assertIn('"step_ids": ["capture", "review"]', str(prompt))

    async def test_a_missing_or_broken_brief_never_changes_the_decision(self):
        for extra in ({}, {'brief': 'nonsense'}, {'brief': {'causes': 3}}):
            result, _ = await self.assess({'decision': 'retry', 'summary': 'S', 'next_action': 'N', **extra})
            self.assertEqual(('retry', 'S', 'N'), (result['decision'], result['summary'], result['next_action']))
            self.assertNotIn('brief', result)


if __name__ == '__main__':
    unittest.main()
