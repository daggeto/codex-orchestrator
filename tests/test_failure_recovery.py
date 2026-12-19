"""Pure presentation contracts for saved failure evidence."""
import unittest

from orchestrator.api.failure_recovery import presentation
from orchestrator.fallback import USAGE_LIMIT_PAUSE


class FailureRecoveryTests(unittest.TestCase):
    def present(self, variables=None, steps=None, **state):
        task = {'status': 'failed', 'kind': 'workflow', 'phase': 'Stopped'}
        run = {'run_id': 'run', 'workflow_name': 'small-change',
               'state': {'variables': variables or {}, **state}}
        return presentation(task, run, steps or [])

    def step(self, step_id='review'):
        return {'run_id': 'run', 'step_id': step_id, 'agent_id': 'agent', 'status': 'failed'}

    def test_blocked_applicability_rationale_and_raw_cause(self):
        raw = 'UX gate: select feature through scope recovery'
        result = self.present({
            'ux_gate_failure': {'owning_step': 'ux-applicability'},
            'ux_contract': {'applicability': None, 'artifacts': [
                {'step_id': 'ux-applicability', 'record': {'impact': 'material', 'rationale': ' X '}},
                {'step_id': 'other', 'record': {'rationale': 'Not the owning step'}},
            ]},
        }, error=raw)
        self.assertEqual('scope', result['category'])
        self.assertEqual('X', result['reason'])
        self.assertEqual('recorded', result['reason_source'])
        self.assertTrue(result['problem'].startswith(
            'Stopped before implementation: this request includes UI changes that the Small change workflow'))
        self.assertEqual(raw, result['details'])
        self.assertFalse(result['implemented'])

    def test_scope_without_record_uses_category_reason(self):
        result = self.present({'ux_gate_failure': {'requires_planning': True}})
        self.assertEqual('scope', result['category'])
        self.assertEqual("The Small change workflow can't plan this request as written.", result['reason'])
        self.assertEqual('category', result['reason_source'])

    def test_other_categories_have_reasons_without_implementation(self):
        cases = [
            ('agent', {}, [self.step()], {}),
            ('validation', {'validation_stop': True}, [], {}),
            ('limit', {'_usage_pause': {'reason': 'Provider limit'}}, [], {'phase': USAGE_LIMIT_PAUSE}),
        ]
        for category, variables, steps, state in cases:
            with self.subTest(category=category):
                result = self.present(variables, steps, **state)
                self.assertEqual(category, result['category'])
                self.assertTrue(result['reason'])
                self.assertEqual('category', result['reason_source'])
                self.assertFalse(result['implemented'])

    def test_implementation_progress_is_retained(self):
        result = self.present({'ux_gate_failure': {'requires_planning': True}}, [self.step('implement')])
        self.assertTrue(result['implemented'])
        self.assertTrue(result['problem'].startswith('Stopped during implementation:'))
        self.assertEqual('Existing files and saved outputs are retained.', result['progress'])

    def test_rationale_fallbacks_and_malformed_optional_evidence(self):
        for record, contract, expected in [
            ({'applicability': {'rationale': 'Nested reason'}}, {}, 'Nested reason'),
            ({'material_question': 'Unresolved question'}, {}, 'Unresolved question'),
            ({'rationale': 42, 'applicability': []}, {'applicability': {'rationale': 'Saved reason'}}, 'Saved reason'),
        ]:
            with self.subTest(expected=expected):
                result = self.present({'ux_gate_failure': {'owning_step': 'missing'},
                    'ux_contract': {**contract, 'artifacts': [None, {'step_id': 'assessment', 'record': record}]}})
                self.assertEqual(expected, result['reason'])
        result = self.present({'ux_gate_failure': {'owning_step': 'missing'},
                               'ux_contract': {'artifacts': 'invalid', 'applicability': []}})
        self.assertEqual('category', result['reason_source'])
        self.assertNotIn('includes UI changes', result['problem'])
