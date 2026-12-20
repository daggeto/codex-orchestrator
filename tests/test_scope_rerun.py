"""Rerunning the stopped step after a scope stop. Written in the source stage; QA owns execution."""
import unittest

from orchestrator.state.store import WorkflowRunRecord
from orchestrator.workflows import builtins
from orchestrator.workflows.engine import continuation_checkpoint, scope_stop


def scope_record(workflow):
    variables = {
        'scope_suggestions': [{'title': 'Keep', 'disposition': 'keep'}], 'scope_suggestions_error': '',
        'ux_gate_failure': {'owning_step': 'ux-applicability', 'requires_planning': True},
        'task_description': 'Build the runner',
    }
    return WorkflowRunRecord(run_id='scope', workflow_name=workflow.name, status='failed',
        config={'workflow_signature': workflow.signature, 'review_policy': workflow.review_policy,
                'ux_policy_version': workflow.ux_policy_version},
        state={'checkpoint': {'next_step': 'ux-applicability', 'variables': variables, 'iteration': 2, 'threads': {}}})


class ScopeRerunTests(unittest.TestCase):
    def test_scope_stop_still_needs_a_choice_by_default(self):
        workflow = builtins.small_change_workflow()
        with self.assertRaisesRegex(ValueError, 'requires a workflow choice'):
            continuation_checkpoint(workflow, scope_record(workflow))

    def test_rerun_discards_the_split_and_retries_the_stopped_step(self):
        workflow = builtins.small_change_workflow()
        record = scope_record(workflow)
        checkpoint = continuation_checkpoint(workflow, record, rerun_scope=True)
        self.assertEqual(checkpoint['next_step'], 'ux-applicability')
        self.assertFalse(scope_stop(checkpoint['variables']))
        self.assertEqual(checkpoint['variables']['task_description'], 'Build the runner')
        # The saved run is untouched until the continuation is accepted.
        self.assertTrue(record.state['checkpoint']['variables']['scope_suggestions'])
        # The accepted checkpoint resumes without the flag, as the engine does.
        record.state['checkpoint'] = checkpoint
        self.assertEqual(continuation_checkpoint(workflow, record)['next_step'], 'ux-applicability')

    def test_rerun_drops_escalated_plan_and_scope_reason(self):
        workflow = builtins.small_change_workflow()
        record = scope_record(workflow)
        variables = record.state['checkpoint']['variables']
        variables.update(scope_suggestions=[], feedback_plan='Too big\nSCOPE_ESCALATION',
                         checkpoint_reason='The request exceeds the selected workflow')
        cleaned = continuation_checkpoint(workflow, record, rerun_scope=True)['variables']
        self.assertNotIn('feedback_plan', cleaned)
        self.assertNotIn('checkpoint_reason', cleaned)


if __name__ == '__main__':
    unittest.main()
