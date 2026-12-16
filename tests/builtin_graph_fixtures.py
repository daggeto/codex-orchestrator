"""Compile migrated defaults without restoring a production registration table."""
from orchestrator.workflows.builtins import builtin_graph_seeds
from orchestrator.workflows.graph import compile_graph, parse_graph
from orchestrator.workflows.step_types import build_steps
from orchestrator.workflows.engine import Workflow


def migrated_workflows():
    workflows = {}
    for seed in builtin_graph_seeds(include_retired=True):
        graph, errors = parse_graph(seed)
        if errors:
            raise AssertionError(errors)
        roles = Workflow(name=graph.name, steps=build_steps(graph.nodes)).required_roles
        workflows[graph.name] = compile_graph(graph, dict.fromkeys(roles, object()))
    return workflows


def specialist_steps_fixture():
    """Exercise shared specialist/approval step classes, not the registered feature graph.

    The shipped feature is an ordinary graph. These class-level regressions need
    a test-only composition of the steps shared by ui-small/backend-feature and
    the generic durable approval class, without restoring a production registry.
    """
    from orchestrator.workflows.builtins import _feature_workflow, _final_checks
    from orchestrator.workflows.plan_approval import PlanApprovalStep
    workflow = _final_checks(_feature_workflow())
    workflow.name = 'specialist-steps-fixture'
    index = next(i for i, step in enumerate(workflow.steps) if step.step_id == 'implement')
    workflow.steps.insert(index, PlanApprovalStep('plan-approval', author_role='architect',
        sources=['ux_assessment', 'plan'], targets={'ux-assess': 'UX planning', 'plan': 'Technical planning'},
        next_step='implement'))
    workflow.initial_variables.update(_requires_plan_approval=True, ux_criteria='Test UX criteria')
    return workflow
