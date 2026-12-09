"""Seed for the editable design-system graph: create the repository design system
from the code or from scratch, or apply a change request. Local only.

The design system page starts tasks with the mode as the first prompt line
(for example ``Design system from scratch (Mode: scratch)``). The direction
approval step doubles as the interview: answers loop back to ``discover``.
"""
from __future__ import annotations

DESIGN_SYSTEM_WORKFLOW = 'design-system'

SCOPE = (
    '\n\nEdit only the design-system/ folder. Never change application code. Do not run tests, '
    'builds or installs. Do not push, publish, merge or restart services.'
)
MODES = (
    'Request: {{task}}\nCheckout: {{cwd}}\n\n'
    'The first line of the request names the mode, for example "(Mode: scratch)":\n'
    '- Mode: extract. Derive the design system from the code that exists: tokens, components, '
    'layout, copy and state patterns, citing real paths. Propose fixes for obvious inconsistencies '
    'instead of silently changing them.\n'
    '- Mode: scratch. Create a new visual language. Existing code is context, not a constraint. '
    'This works in repositories with little or no UI.\n'
    '- Mode: update. Apply the requested change to the existing design-system/ and keep '
    'everything else as it is.\n'
    'Without a mode line, use update when design-system/ exists and extract otherwise.\n\n'
)

DESIGN_SYSTEM_GRAPH = {
    'name': DESIGN_SYSTEM_WORKFLOW,
    'description': 'Design system: create one from the code or from scratch, or apply a change request. '
                   'Direction approval, build, advisory review, then human acceptance. Edits only design-system/; '
                   'local only.',
    'entry': 'discover',
    'max_iterations': 30,
    'prepare_worktree': True,
    'nodes': [
        {'id': 'discover', 'label': 'Direction', 'kind': 'agent', 'profile': 'design-system-architect',
         'instructions': MODES +
            'Read what you need first: the UI code (styles, tokens, components, main screens) and any '
            'existing design-system/ folder. Do not edit files in this step.\n\n'
            'Then propose the direction:\n'
            '- extract: what you found (with paths), inconsistencies, and the principles, color roles, '
            'type scale, spacing, radius and component inventory you will document.\n'
            '- scratch: one coherent direction (principles, personality, color roles with intended hues, '
            'type families and scale, density, shape, motion) and the component inventory.\n'
            '- update: exactly what changes in which files, and what stays.\n\n'
            'Questions: for scratch, ask 3 to 6 questions in one round about product and audience, '
            'personality, two or three admired references, the look to avoid, platforms and themes, and '
            'the accessibility target, each with the default you would use. For extract and update, ask '
            'only about real ambiguities; otherwise write "none".\n\n'
            'If this is a revision, the developer\'s answers and requested changes come first:\n'
            '{{direction-approval.summary}}\n\nBuilder feedback: {{build.summary}}' + SCOPE,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['findings', 'direction', 'questions'],
         'effort': 'high',
         'position': {'x': 40.0, 'y': 40.0}},
        {'id': 'direction-approval', 'label': 'Direction approval', 'kind': 'human',
         'instructions': 'The design system direction is ready.\n\n'
            'Findings:\n{{discover.outputs.findings}}\n\n'
            'Direction:\n{{discover.outputs.direction}}\n\n'
            'Questions:\n{{discover.outputs.questions}}\n\n'
            'Reply approved to build it (open questions take their defaults), or answer the questions '
            'and describe changes, and the direction will be revised.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 340.0, 'y': 40.0}},
        {'id': 'build', 'label': 'Build design system', 'kind': 'agent', 'profile': 'design-system-architect',
         'instructions': MODES +
            'Approved direction:\n{{discover.outputs.direction}}\n\n'
            'Developer answers and notes: {{direction-approval.summary}}\n\n'
            'Write or edit design-system/ following the folder contract in your instructions. For update, '
            'change only what the request needs. Every time: add a dated entry at the top of '
            'project/changes.md, set lastChange in project/design-system.json, and regenerate '
            'css/tokens.css when tokens change. The orchestrator\'s design system page must load the '
            'folder: valid JSON, a README and tokens.json.\n\n'
            'If this is a revision, address the developer\'s acceptance feedback first: '
            '{{acceptance.summary}}\n\nCommit all changes in {{cwd}}. If the direction cannot work, '
            'return blocked with the reason.' + SCOPE,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['changes', 'app_followups'],
         'position': {'x': 640.0, 'y': 40.0}},
        {'id': 'review', 'label': 'Advisory design system review', 'kind': 'agent', 'profile': 'feature-ux-designer',
         'instructions': 'Review the design system changes in git diff {{task_baseline}}..HEAD in {{cwd}} '
            '(only design-system/).\n\nRequest: {{task}}\nReported changes: {{build.outputs.changes}}\n\n'
            'Check: text and icon tokens reach 4.5:1 on the surfaces they are meant for in every theme; '
            'focus is visible; every token has a role name and a usage line; every component has a '
            'guideline; rules are specific and consistent with the tokens; no generic AI styling; '
            'project/design-system.json and tokens.json are valid. Report problems first with file '
            'evidence, then polish. Advisory only: do not edit files or grant approval.',
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['findings', 'polish'],
         'position': {'x': 940.0, 'y': 40.0}},
        {'id': 'acceptance', 'label': 'Acceptance', 'kind': 'human',
         'instructions': 'The design system is ready for your review.\n\n'
            'Worktree: {{cwd}}\nPreview it on the repository\'s Design system page; open design system '
            'tasks there link to their unmerged version.\n\n'
            'Changes:\n{{build.outputs.changes}}\n\n'
            'Review findings:\n{{review.outputs.findings}}\n\nPolish: {{review.outputs.polish}}\n\n'
            'App follow-ups (not done here):\n{{build.outputs.app_followups}}\n\n'
            'Reply approved to finish, then merge the worktree, or describe the changes you want.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 1240.0, 'y': 40.0}},
    ],
    'edges': [
        {'id': 'discover-approval', 'from': 'discover', 'to': 'direction-approval', 'relation': 'review',
         'condition': '*', 'note': 'Answers and requested changes return to the direction step'},
        {'id': 'approval-build', 'from': 'direction-approval', 'to': 'build', 'relation': 'handoff',
         'condition': 'approved', 'note': 'Files are written only after the direction is approved'},
        {'id': 'build-discover', 'from': 'build', 'to': 'discover', 'relation': 'handoff', 'condition': 'blocked',
         'note': 'A direction that cannot work goes back through approval'},
        {'id': 'build-review', 'from': 'build', 'to': 'review', 'relation': 'handoff', 'condition': 'done',
         'note': 'One advisory review; findings never trigger repairs'},
        {'id': 'review-acceptance', 'from': 'review', 'to': 'acceptance', 'relation': 'handoff',
         'condition': 'done', 'note': 'The developer decides which findings to fix'},
        {'id': 'acceptance-build', 'from': 'acceptance', 'to': 'build', 'relation': 'handoff',
         'condition': 'changes_requested', 'note': 'Requested fixes return to the builder'},
    ],
}
