"""Seed for the editable feature-designed graph: the feature workflow with Claude Design first.

A Claude Design step runs ``/design`` on a folder prepared from the design
interview, in an embedded terminal, and waits until the folder contract is
written. A person approves the screens (or sends changes back into the same
Claude session), and the approved folder becomes ``{{design_file}}`` for the
UX brief, plan, implementation and UX review that follow, exactly as in
``feature``. The default ``feature`` graph is unchanged.
"""
from __future__ import annotations

import copy

from orchestrator.workflows.feature_graph import FEATURE_GRAPH

FEATURE_DESIGNED_WORKFLOW = 'feature-designed'

DESIGN_NODE = {
    'id': 'design', 'label': 'Claude Design', 'kind': 'design', 'profile': None,
    'instructions': 'Read {{design_folder}}/INSTRUCTIONS.md and follow it.',
    'allowed_statuses': ['done', 'blocked'], 'outputs': ['design_folder', 'canvas_url', 'screens', 'decisions'],
    'position': {'x': -560.0, 'y': 40.0},
}
APPROVAL_NODE = {
    'id': 'design-approval', 'label': 'Design Approval', 'kind': 'human',
    'instructions': 'Claude Design finished the screens for this feature.\n\n'
        'Canvas: {{design.outputs.canvas_url}}\nFolder: {{design.outputs.design_folder}}\n\n'
        'Decisions to confirm:\n{{design.outputs.decisions}}\n\n'
        'Approve to hand the design to the UX brief and plan, or describe the changes you want. '
        'Changes go back to the same Claude Design session.',
    'allowed_statuses': ['approved', 'changes_requested'], 'outputs': [],
    'position': {'x': -260.0, 'y': 40.0},
}


def _graph() -> dict:
    graph = copy.deepcopy(FEATURE_GRAPH)
    graph.update(
        name=FEATURE_DESIGNED_WORKFLOW,
        description='Feature with Claude Design first: Claude Design designs every screen from a prepared brief, '
                    'you approve the screens, then the feature workflow (UX brief, plan, approval, '
                    'implementation, review, checks, UX review, acceptance) builds it. Local only.',
        entry='design',
        max_iterations=FEATURE_GRAPH['max_iterations'] + 20,
    )
    graph['nodes'] = [copy.deepcopy(DESIGN_NODE), copy.deepcopy(APPROVAL_NODE), *graph['nodes']]
    graph['edges'] = [
        {'id': 'design-review', 'from': 'design', 'to': 'design-approval', 'relation': 'review', 'condition': '*',
         'note': 'Requested changes go back into the Claude Design session'},
        {'id': 'design-ux', 'from': 'design-approval', 'to': 'ux', 'relation': 'handoff', 'condition': 'approved',
         'note': 'The approved folder becomes the design for the UX brief'},
        *graph['edges'],
    ]
    return graph


FEATURE_DESIGNED_GRAPH = _graph()
# An approved, unchanged design lets plan approval pass (workflows/approved_brief.py).
from orchestrator.workflows.approved_brief import adopt  # noqa: E402

adopt(FEATURE_DESIGNED_WORKFLOW, FEATURE_DESIGNED_GRAPH)

# UX, screenshot and escalation steps a task can skip through its lanes (workflows/lanes.py).
from orchestrator.workflows.lanes import apply_conditions  # noqa: E402

apply_conditions(FEATURE_DESIGNED_WORKFLOW, FEATURE_DESIGNED_GRAPH)
