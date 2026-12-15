"""Fixed assistant proposals honor the same ownership boundary as direct saves."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from orchestrator.builder_assistant import chat, check_proposal, system_prompt
from orchestrator.workflows.builtins import builtin_graph_seeds
from builtin_graph_fixtures import migrated_workflows


class FixedBuilderProposalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.definition = next(s for s in builtin_graph_seeds() if s['name'] == 'small-change')
        self.orch = SimpleNamespace(roles=dict.fromkeys(migrated_workflows()['small-change'].required_roles))

    def test_allowed_patch_preserves_structure_and_other_unsaved_values(self):
        before = deepcopy(self.definition)
        self.definition['description'] = 'Unsaved description'
        proposal, errors = check_proposal(self.orch, 'workflow', {'workflow': {
            'max_iterations': 77, 'nodes': [{'id': 'review', 'position': {'x': 16, 'y': 32}}]}},
            fixed_definition=self.definition)
        self.assertEqual(errors, [])
        result = proposal['workflow']
        self.assertEqual(result['description'], 'Unsaved description')
        self.assertEqual(result['max_iterations'], 77)
        self.assertEqual(result['settings'], before['settings'])
        self.assertEqual(result['edges'], before['edges'])
        self.assertEqual(result['nodes'][0], before['nodes'][0])
        self.assertEqual(next(n for n in result['nodes'] if n['id'] == 'review')['position'], {'x': 16, 'y': 32})
        self.assertEqual(proposal['profiles'], [])

    def test_incompatible_proposals_produce_no_applicable_card(self):
        for raw in [
            {'workflow': self.definition},
            {'workflow': {'description': 'Allowed'}, 'profiles': [{'name': 'new'}]},
            {'workflow': {'nodes': [{'id': 'extra', 'position': {'x': 4}}]}},
            {'workflow': {'nodes': [{'id': 'review', 'kind': 'human'}]}},
            {'workflow': {'settings': {'internal': True}}},
            {'workflow': {'max_iterations': 0}},
            {'workflow': {'nodes': [{'id': 'review', 'position': {'x': float('inf')}}]}},
        ]:
            with self.subTest(raw=raw):
                proposal, errors = check_proposal(self.orch, 'workflow', raw, fixed_definition=self.definition)
                self.assertIsNone(proposal)
                self.assertTrue(errors)

    def test_fixed_prompt_has_no_ordinary_graph_or_profile_instructions(self):
        prompt = system_prompt(self.orch, 'workflow', self.definition)
        self.assertIn('only the description, step limit', prompt)
        self.assertIn('Do not propose profiles, new steps', prompt)
        self.assertNotIn('"kind": "agent | human"', prompt)
        self.assertNotIn('Agent profile JSON', prompt)
        self.assertIn('"id": "review"', prompt)

    async def test_chat_uses_stored_fixed_policy_even_without_draft_context(self):
        import json
        self.orch.workflow_defs = SimpleNamespace(get=AsyncMock(return_value={'definition': self.definition}))
        response = 'A clearer description.\n```builder-proposal\n' + json.dumps({
            'workflow': {'description': 'Clearer description'}}) + '\n```'
        with patch('orchestrator.builder_assistant.get_provider'), \
             patch('orchestrator.builder_assistant._command', return_value=[]) as command, \
             patch('orchestrator.builder_assistant._run', AsyncMock(return_value=(0, '', ''))), \
             patch('orchestrator.builder_assistant._reply_text', return_value=response):
            result = await chat(self.orch, {'kind': 'workflow', 'editing': 'small-change',
                'provider': 'codex', 'messages': [{'role': 'user', 'content': 'Improve the description'}]})
        self.orch.workflow_defs.get.assert_awaited_once_with('small-change')
        self.assertIn('fixed steps and settings', command.call_args.args[3])
        self.assertEqual(result['problems'], [])
        self.assertEqual(result['proposal']['workflow']['description'], 'Clearer description')
        self.assertEqual(result['proposal']['workflow']['nodes'], self.definition['nodes'])
