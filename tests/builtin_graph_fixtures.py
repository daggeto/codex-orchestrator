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
