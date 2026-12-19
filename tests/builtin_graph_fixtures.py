"""Compile migrated defaults without restoring a production registration table."""
from orchestrator.workflows.builtins import builtin_graph_seeds
from orchestrator.workflows.graph import compile_graph, parse_graph
from orchestrator.workflows.step_types import build_steps
from orchestrator.workflows.engine import Workflow


def migrated_workflows():
    workflows = {}
    for seed in builtin_graph_seeds():
        graph, errors = parse_graph(seed)
        if errors:
            raise AssertionError(errors)
        roles = Workflow(name=graph.name, steps=build_steps(graph.nodes)).required_roles
        workflows[graph.name] = compile_graph(graph, dict.fromkeys(roles, object()))
    return workflows


def reviewer_cycle_fixture():
    """Shared specialist steps with the reviewer cycle and final checks, no approval gate.

    The shipped feature is an ordinary graph. Class-level regressions use this
    test-only composition instead of a production registration.
    """
    from orchestrator.workflows.builtins import _feature_workflow, _final_checks
    workflow = _final_checks(_feature_workflow())
    workflow.name = 'reviewer-cycle-fixture'
    return workflow


def specialist_steps_fixture():
    """reviewer_cycle_fixture plus the generic durable plan approval class."""
    from orchestrator.workflows.plan_approval import PlanApprovalStep
    workflow = reviewer_cycle_fixture()
    workflow.name = 'specialist-steps-fixture'
    index = next(i for i, step in enumerate(workflow.steps) if step.step_id == 'implement')
    workflow.steps.insert(index, PlanApprovalStep('plan-approval', author_role='architect',
        sources=['ux_assessment', 'plan'], targets={'ux-assess': 'UX planning', 'plan': 'Technical planning'},
        next_step='implement'))
    workflow.initial_variables.update(_requires_plan_approval=True, ux_criteria='Test UX criteria')
    return workflow
