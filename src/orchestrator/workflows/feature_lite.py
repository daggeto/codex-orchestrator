"""Seed for the editable feature-lite graph: MVP planning, one implementation,
an advisory source review and a human acceptance step. Local only."""
from __future__ import annotations

from orchestrator.workflows.handoff import HOW_TO_RUN_INSTRUCTIONS, HOW_TO_RUN_SECTION

FEATURE_LITE_WORKFLOW = 'feature-lite'

MANUAL_ONLY = (
    '\n\nDo not run tests, typecheck, lint, builds, browser checks, or install dependencies. '
    'Manual acceptance is pending. Do not push, publish, merge, or restart services.'
)
MVP_BRIEF = (
    'Define one real end-to-end MVP slice using existing patterns. Include essential '
    'failure handling, numbered acceptance criteria, exclusions, disclosed shortcuts '
    'and deferred improvements. Mocks or disposable shortcuts must be explicitly '
    'disclosed for developer approval. Keep the plan concise and source-grounded. '
    'Do not make optional polish or future extensibility prerequisites. '
    'Do not edit files.\n\nRequest: {{task}}\nCheckout: {{cwd}}\n\n'
)
ADVISORY_REVIEW = (
    'You provide one advisory source review for feature-lite. Inspect the committed '
    'task diff and relevant dependencies for correctness, security, data loss, '
    'regressions and usability against the approved MVP criteria. Report broken '
    'criteria and serious risks first, with file/line evidence and impact. Separate '
    'polish and future improvements. Do not grant or deny approval, edit files, '
    'request specialist consultation, or initiate repairs. All findings are '
    'unresolved follow-up work for the developer to select.'
)

# Seed for the editable feature-lite graph. Node profiles are repository roles.
FEATURE_LITE_GRAPH = {
    'name': FEATURE_LITE_WORKFLOW,
    'description': 'MVP: UX brief, technical plan, developer approval, implement, one advisory review, '
                   'then human acceptance. Local only; never publishes.',
    'entry': 'ux',
    'max_iterations': 30,
    'prepare_worktree': True,
    'nodes': [
        {'id': 'ux', 'label': 'MVP UX Brief', 'kind': 'agent', 'profile': 'senior-ux-designer',
         'instructions': MVP_BRIEF + 'Design folder: {{design_file}}\n\n'
            'Own the user flow and experience criteria. '
            'For backend work describe relevant user impact without inventing UI work. '
            'If a design folder is named, work in design folder mode: read it as direction, not '
            'source, and put in design_spec, in codebase terms only, each screen and element mapped '
            'to an existing component or pattern, design tokens mapped to project tokens, exact '
            'copy and the states you added. Never include HTML or CSS from the design. Otherwise '
            'set design_spec to "No design folder provided."' + MANUAL_ONLY,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['user_flow', 'experience_criteria', 'design_spec'],
         # The brief shapes every later step, so it gets the deeper reasoning pass.
         'effort': 'high',
         'position': {'x': 40.0, 'y': 40.0}},
        {'id': 'plan', 'label': 'MVP Technical Plan', 'kind': 'agent', 'profile': 'architect',
         'instructions': MVP_BRIEF +
            'UX brief: {{ux.summary}}\nUser flow: {{ux.outputs.user_flow}}\n'
            'Experience criteria: {{ux.outputs.experience_criteria}}\n'
            'Design spec: {{ux.outputs.design_spec}}\n\n'
            'Treat the design spec as direction: plan with the existing components, tokens and '
            'patterns it maps to, never the design\'s own markup or raw values.\n\n'
            'Consolidate UX decisions into a feasible technical plan with contracts, '
            'data changes, essential safety constraints and manual acceptance steps. '
            'Respect the original request and identify any deviations.\n\n'
            'If this is a revision, address the latest feedback first:\n'
            'Developer: {{plan-approval.summary}}\nImplementer: {{implement.summary}}' + MANUAL_ONLY,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['directions', 'acceptance_criteria', 'manual_acceptance_steps', 'shortcuts'],
         'position': {'x': 340.0, 'y': 40.0}},
        {'id': 'plan-approval', 'label': 'Developer Plan Approval', 'kind': 'human',
         'instructions': 'The MVP plan is ready for your approval.\n\n'
            'Acceptance criteria:\n{{plan.outputs.acceptance_criteria}}\n\n'
            'Disclosed shortcuts: {{plan.outputs.shortcuts}}\n\n'
            'Reply approved to start implementation, or describe the changes you want and the architect will revise the plan.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 640.0, 'y': 40.0}},
        {'id': 'implement', 'label': 'MVP Implementation', 'kind': 'agent', 'profile': 'implementer',
         'instructions': 'Implement the approved MVP slice in {{cwd}} using existing patterns.\n\n'
            'Request: {{task}}\n\nUX brief: {{ux.summary}}\nDesign spec:\n{{ux.outputs.design_spec}}\n\n'
            'The design spec is direction: build it with the project\'s existing components, '
            'tokens and code patterns. Do not copy markup, class names, inline styles or raw '
            'colors and sizes from the design.\n\n'
            'Plan:\n{{plan.outputs.directions}}\n\n'
            'Acceptance criteria:\n{{plan.outputs.acceptance_criteria}}\n\n'
            'If this is a revision, address the developer\'s acceptance feedback first: {{acceptance.summary}}\n\n'
            'Preserve unrelated edits and commit all task changes. Do not silently expand scope. '
            'Report the built behavior, exclusions, shortcuts, checks not run, and short manual '
            'acceptance steps including essential failure cases. If the plan cannot work, return '
            'blocked with the concrete blocker and do not claim delivery.' + HOW_TO_RUN_INSTRUCTIONS + MANUAL_ONLY,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['changes', 'exclusions', 'checks_not_run', 'manual_acceptance_steps', 'how_to_run'],
         'position': {'x': 940.0, 'y': 40.0}},
        {'id': 'advisory-review', 'label': 'Advisory MVP Review', 'kind': 'agent', 'profile': 'advisory-reviewer',
         'instructions': ADVISORY_REVIEW + '\n\nRequest: {{task}}\n\n'
            'Acceptance criteria:\n{{plan.outputs.acceptance_criteria}}\n\n'
            'Reported changes: {{implement.outputs.changes}}\n\n'
            'Inspect git diff {{task_baseline}}..HEAD in {{cwd}}. Return done with findings '
            '(broken criteria and serious risks) and polish (non-blocking improvements).' + MANUAL_ONLY,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['findings', 'polish'],
         'position': {'x': 1240.0, 'y': 40.0}},
        {'id': 'acceptance', 'label': 'Manual acceptance', 'kind': 'human',
         'instructions': 'The MVP is implemented and ready for your manual acceptance.\n\n'
            + HOW_TO_RUN_SECTION +
            'Worktree: {{cwd}}\n\n'
            'Manual acceptance steps:\n{{implement.outputs.manual_acceptance_steps}}\n\n'
            'Checks not run: {{implement.outputs.checks_not_run}}\n'
            'Exclusions: {{implement.outputs.exclusions}}\n\n'
            'Advisory findings (unresolved, not source approval):\n{{advisory-review.outputs.findings}}\n\n'
            'Polish: {{advisory-review.outputs.polish}}\n\n'
            'Reply approved to finish, or describe the fixes you want and the implementer will make them. '
            'Nothing is merged, published or restarted automatically.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 1540.0, 'y': 40.0}},
    ],
    'edges': [
        {'id': 'ux-plan', 'from': 'ux', 'to': 'plan', 'relation': 'handoff', 'condition': 'done',
         'note': 'The architect builds on the UX brief'},
        {'id': 'plan-review', 'from': 'plan', 'to': 'plan-approval', 'relation': 'review', 'condition': '*',
         'note': 'Requested plan changes return to the architect'},
        {'id': 'approval-implement', 'from': 'plan-approval', 'to': 'implement', 'relation': 'handoff',
         'condition': 'approved', 'note': 'Implementation starts only after developer approval'},
        {'id': 'implement-plan', 'from': 'implement', 'to': 'plan', 'relation': 'handoff', 'condition': 'blocked',
         'note': 'A plan that cannot work goes back to the architect and through approval again'},
        {'id': 'implement-review', 'from': 'implement', 'to': 'advisory-review', 'relation': 'handoff',
         'condition': 'done', 'note': 'One advisory review; findings never trigger repairs'},
        {'id': 'review-acceptance', 'from': 'advisory-review', 'to': 'acceptance', 'relation': 'handoff',
         'condition': 'done', 'note': 'The developer decides which findings to fix'},
        {'id': 'acceptance-implement', 'from': 'acceptance', 'to': 'implement', 'relation': 'handoff',
         'condition': 'changes_requested', 'note': 'Fixes the developer requests return to the implementer'},
    ],
}

# Screenshots of the MVP are shown at manual acceptance (workflows/capture.py).
from orchestrator.workflows.capture import insert_capture  # noqa: E402

insert_capture(FEATURE_LITE_GRAPH, 'advisory-review', 'acceptance')

# UX, screenshot and escalation steps a task can skip through its lanes (workflows/lanes.py).
from orchestrator.workflows.lanes import apply_conditions  # noqa: E402

apply_conditions('feature-lite', FEATURE_LITE_GRAPH)
