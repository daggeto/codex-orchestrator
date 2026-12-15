"""The "how to run and test it" handoff from implementers to the person accepting the work.

Implement nodes report a required ``how_to_run`` output, and the human acceptance
nodes show it first. The seeded graphs use these strings directly; ``adopt`` adds
them to stored graphs without replacing any edited wording.
"""
from __future__ import annotations

from typing import Any

HOW_TO_RUN = 'how_to_run'
HOW_TO_RUN_INSTRUCTIONS = (
    '\n\nReport how_to_run for the person who will try this by hand: the exact command to start it '
    'from the worktree, the URL or route to open, any test data, env vars or secrets it needs '
    '(names only, never values) and where they come from, sandbox or account setup, and what to '
    'click or call to see the change. Add deploy or preview notes when the change only works '
    'deployed. If it cannot run locally, say so and why.'
)
HOW_TO_RUN_SECTION = 'How to run it:\n{{implement.outputs.how_to_run}}\n\n'
# The human node that accepts each graph's implementation.
ACCEPTANCE_NODES = {'feedback': 'human-review', 'feature': 'acceptance',
                    'feature-lite': 'acceptance', 'feature-designed': 'acceptance'}


def with_section(instructions: str) -> str:
    """Put the how-to-run section right after the acceptance prompt's opening paragraph."""
    head, sep, rest = instructions.partition('\n\n')
    return head + sep + HOW_TO_RUN_SECTION + rest if sep else instructions + '\n\n' + HOW_TO_RUN_SECTION.rstrip()


def adopt(name: str, data: dict[str, Any]) -> bool:
    """Add the handoff to a stored graph's implement and acceptance nodes. Returns whether it changed."""
    acceptance = ACCEPTANCE_NODES.get(name)
    if not acceptance:
        return False
    changed = False
    for node in data.get('nodes', []):
        if node.get('id') == 'implement' and node.get('kind') == 'agent':
            outputs = list(node.get('outputs') or [])
            if HOW_TO_RUN not in outputs:
                node['outputs'] = [*outputs, HOW_TO_RUN]
                node['instructions'] = (node.get('instructions') or '') + HOW_TO_RUN_INSTRUCTIONS
                changed = True
        elif node.get('id') == acceptance and node.get('kind') == 'human':
            if '{{implement.outputs.how_to_run}}' not in (node.get('instructions') or ''):
                node['instructions'] = with_section(node.get('instructions') or '')
                changed = True
    return changed
