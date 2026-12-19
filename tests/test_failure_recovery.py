"""Pure presentation contracts for saved failure evidence."""
import unittest

from orchestrator.api.failure_recovery import presentation
from orchestrator.fallback import USAGE_LIMIT_PAUSE


class FailureRecoveryTests(unittest.TestCase):
    def present(self, variables=None, steps=None, workflow_name='small-change', **state):
        task = {'status': 'failed', 'kind': 'workflow', 'phase': 'Stopped'}
        run = {'run_id': 'run', 'workflow_name': workflow_name,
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

    def test_relevant_rationale_fallbacks_and_material_question_priority(self):
        for record, contract, expected in [
            ({'applicability': {'impact': 'material', 'rationale': 'Nested reason'}}, {}, 'Nested reason'),
            ({'material_question': ' Unresolved question ', 'rationale': 'Generic mapping reason'}, {}, 'Unresolved question'),
            ({'impact': 'unresolved', 'rationale': 42, 'applicability': []},
             {'applicability': {'impact': 'material', 'rationale': 'Saved reason'}}, 'Saved reason'),
        ]:
            with self.subTest(expected=expected):
                result = self.present({'ux_gate_failure': {'owning_step': 'assessment'},
                    'ux_contract': {**contract, 'artifacts': [None, {'step_id': 'assessment', 'record': record}]}})
                self.assertEqual(expected, result['reason'])
                self.assertEqual('recorded', result['reason_source'])
                self.assertIn('includes UI changes', result['problem'])

    def test_scope_stop_does_not_use_exempt_or_unrelated_rationale(self):
        exempt = {'impact': 'exempt', 'rationale': 'Backend-only change; no user-facing impact'}
        material = {'impact': 'material', 'rationale': 'An unrelated UI change'}
        for gate, artifacts in [
            ({'owning_step': 'assessment'}, [{'step_id': 'assessment', 'record': exempt}]),
            ({'owning_step': 'assessment'}, [{'step_id': 'assessment', 'record': {'rationale': 'Generic record'}}]),
            ({'owning_step': 'missing'}, [{'step_id': 'other', 'record': material}]),
            ({}, [{'step_id': 'other', 'record': material}]),
            (None, [{'step_id': 'other', 'record': material}]),
            ({'owning_step': 'assessment'}, [
                {'step_id': 'assessment', 'record': material},
                {'step_id': 'assessment', 'record': exempt},
            ]),
            ({'owning_step': 'assessment'}, [
                {'step_id': 'assessment', 'record': material},
                {'step_id': 'assessment'},
            ]),
        ]:
            with self.subTest(gate=gate, artifacts=artifacts):
                raw = 'SCOPE_ESCALATION: request needs broader planning'
                result = self.present({'checkpoint_reason': 'scope stop', 'ux_gate_failure': gate,
                    'ux_contract': {'artifacts': artifacts, 'applicability': exempt}}, error=raw)
                self.assertEqual('scope', result['category'])
                self.assertEqual('category', result['reason_source'])
                self.assertEqual("The Small change workflow can't plan this request as written.", result['reason'])
                self.assertNotIn('includes UI changes', result['problem'])
                self.assertEqual(raw, result['details'])

    def test_saved_applicability_fallback_requires_planning_impact(self):
        for impact, source in [('material', 'recorded'), ('unresolved', 'recorded'),
                               ('exempt', 'category'), (None, 'category')]:
            with self.subTest(impact=impact):
                result = self.present({'ux_gate_failure': {'owning_step': 'missing', 'requires_planning': True},
                    'ux_contract': {'applicability': {'impact': impact, 'rationale': 'Saved reason'}}})
                self.assertEqual(source, result['reason_source'])
                if source == 'recorded':
                    self.assertEqual('Saved reason', result['reason'])

    def test_non_planning_scope_stop_ignores_saved_ux_rationale(self):
        for impact in ('material', 'unresolved'):
            for gate in (None, {}, {'owning_step': 'implement-mapping',
                                    'mapping_kind': 'implementation_mapping'}):
                with self.subTest(impact=impact, gate=gate):
                    raw = 'SCOPE_ESCALATION: implementation exceeds approved scope'
                    result = self.present({
                        'feedback_plan': raw, 'ux_gate_failure': gate,
                        'ux_contract': {
                            'applicability': {'impact': impact, 'rationale': 'Earlier UX rationale'},
                            'artifacts': [
                                {'step_id': 'implement-mapping', 'record': {
                                    'material_question': 'Earlier unresolved UI question'}},
                                {'step_id': 'implement-mapping'},
                            ],
                        },
                    }, [self.step('implement')], workflow_name='feature', error=raw)
                    self.assertEqual('scope', result['category'])
                    self.assertEqual('category', result['reason_source'])
                    self.assertEqual("The Feature workflow can't plan this request as written.", result['reason'])
                    self.assertEqual('This request is bigger than the Feature workflow can handle.', result['problem'])
                    self.assertEqual(raw, result['details'])

    def test_malformed_optional_evidence_uses_category_reason(self):
        for contract in [None, [], {'artifacts': 'invalid', 'applicability': []},
                         {'artifacts': [None, {'step_id': 'assessment', 'record': []}]},
                         {'artifacts': [{'step_id': 'assessment', 'record': {
                             'impact': [], 'applicability': [], 'material_question': 42}}]}]:
            with self.subTest(contract=contract):
                result = self.present({'ux_gate_failure': {'owning_step': 'assessment'}, 'ux_contract': contract})
                self.assertEqual('category', result['reason_source'])
                self.assertNotIn('includes UI changes', result['problem'])
