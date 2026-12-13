"""Seed for the editable design-system graph: create the repository design system
from the code or from scratch, or apply a change request. Local only.

The design system page starts tasks with the mode as the first prompt line
(for example ``Design system from scratch (Mode: scratch)``). The direction
approval step doubles as the interview: answers loop back to ``discover``.

The build is split for time and cost. ``build-foundation`` (the architect, the
strong model) writes the rules, tokens, preview styles and one reference
component; ``build-components`` (a faster writer profile) fills in the remaining
components from that reference on a fresh thread. Both run the deterministic
design system tool (``{{design_system_tool}}``) for css/tokens.css and checks,
and the reviewer starts from the check output.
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
                   'Direction approval, foundation build, component writing, advisory review, then human acceptance. Edits only design-system/; '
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
            'Component inventory (extract and scratch): components are written only when they are needed, so '
            'keep this run small. Mark about six components (at most eight) "now": the basics every main '
            'screen needs (actions, form controls, feedback, layout) plus the one that best shows the system, '
            'which is the reference component. Mark everything else the product will likely need "later": '
            'it goes into project/inventory.md as one line and gets a full guideline through an update task '
            'once a feature needs it. Product-specific pieces are "later" unless a basic screen cannot work '
            'without them. For update, write "none" unless the request adds or removes components.\n\n'
            'Output components: one line per component, exactly "Name | now | what it is" or '
            '"Name | later | what it is", with PascalCase names and the reference component first. '
            'The developer moves components between now, later and dropped before approving.\n\n'
            'Questions: for scratch, ask 3 to 6 questions in one round about product and audience, '
            'personality, two or three admired references, the look to avoid, platforms and themes, and '
            'the accessibility target, each with the default you would use. For extract and update, ask '
            'only about real ambiguities; otherwise write "none".\n\n'
            'If this is a revision, the developer\'s answers and requested changes come first, and their '
            '"Component choices" block sets each component\'s mark in your new components list:\n'
            '{{direction-approval.summary}}\n\nBuilder feedback: {{build-foundation.summary}}' + SCOPE,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['findings', 'direction', 'components', 'questions'],
         'effort': 'high',
         'position': {'x': 40.0, 'y': 40.0}},
        {'id': 'direction-approval', 'label': 'Direction approval', 'kind': 'human',
         'instructions': 'The design system direction is ready.\n\n'
            'Findings:\n{{discover.outputs.findings}}\n\n'
            'Direction:\n{{discover.outputs.direction}}\n\n'
            'Components (Name | now or later | what it is):\n{{discover.outputs.components}}\n\n'
            'Questions:\n{{discover.outputs.questions}}\n\n'
            'Choose which components to build now, list for later or drop, then approve to build it (open '
            'questions take their defaults), or answer the questions and describe changes, and the '
            'direction will be revised.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 340.0, 'y': 40.0}},
        {'id': 'build-foundation', 'label': 'Build foundation', 'kind': 'agent', 'profile': 'design-system-architect',
         'instructions': MODES +
            'Approved direction:\n{{discover.outputs.direction}}\n\n'
            'Developer answers and notes: {{direction-approval.summary}}\n\n'
            'Write or edit design-system/ following the folder contract in your instructions. You own the '
            'foundation: README.md, project/design-system.json, project/README.md, project/patterns.md, '
            'project/changes.md, project/inventory.md, project/tokens.json and project/components/bundle.css.\n\n'
            'Components: the developer\'s "Component choices" block above is final. Without one, use the '
            '"now" and "later" marks in this list:\n{{discover.outputs.components}}\n'
            'Only "build now" components get folders. Write every "list for later" component into '
            'project/inventory.md as "- Name: what it is, the tokens and patterns it will use", and leave '
            'dropped ones out entirely. Put only the styles the build-now components need in bundle.css.\n\n'
            'Write the reference component (README.md and preview.html) completely; it is the template the '
            'writer copies for every other component, so make its headings, depth and preview structure '
            'exemplary and compact.\n\n'
            'Tokens: never write css/tokens.css by hand. After editing tokens.json run:\n'
            '  {{design_system_tool}} tokens design-system\n'
            'Before finishing run:\n'
            '  {{design_system_tool}} check design-system\n'
            'and fix every error that concerns your files (missing component folders are the writer\'s job).\n\n'
            'Every time: add a dated entry at the top of project/changes.md and set lastChange in '
            'project/design-system.json. For update, change only what the request needs; write any component '
            'files the change touches yourself when there are one or two, otherwise leave them to the writer. '
            'When the request asks for planned components, move them from project/inventory.md to '
            'components_todo (or write them yourself) and remove their inventory lines; if the code already '
            'has the component, document the real one and cite its path.\n\n'
            'Output components_todo: one line per component folder the writer still has to create or rewrite, '
            'as "Name: what it is and anything specific to cover", or "none". Output reference: the reference '
            'component\'s folder name.\n\n'
            'If this is a revision, address the developer\'s acceptance feedback first, fixing the foundation '
            'yourself and listing components that need rework in components_todo: {{acceptance.summary}}\n'
            'Writer notes from the last run: {{build-components.summary}}\n\n'
            'Commit all changes in {{cwd}}. If the direction cannot work, return blocked with the reason.' + SCOPE,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['changes', 'reference', 'components_todo', 'app_followups'],
         'effort': 'high',
         'position': {'x': 640.0, 'y': 40.0}},
        {'id': 'build-components', 'label': 'Write components', 'kind': 'agent', 'profile': 'design-system-writer',
         'instructions': 'Checkout: {{cwd}}\nRequest: {{task}}\n\n'
            'The foundation is written. Reference component: {{build-foundation.outputs.reference}}\n\n'
            'Components to write:\n{{build-foundation.outputs.components_todo}}\n\n'
            'Read design-system/project/README.md, design-system/project/tokens.json, '
            'design-system/project/components/bundle.css and the reference component\'s README.md and '
            'preview.html once. Then write each listed component folder to the same standard. Do not edit '
            'tokens.json, css/tokens.css or the reference component.\n\n'
            'When done (or right away if the list says none) run:\n'
            '  {{design_system_tool}} check design-system\n'
            'Fix every error in files you own, run it again, and put its final output (the summary line plus '
            'any remaining errors and warnings) in the check output. Commit all changes in {{cwd}}.\n\n'
            'If a component cannot be written without changing tokens or the foundation, return blocked and '
            'say exactly what the foundation needs.' + SCOPE,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['changes', 'check'],
         'position': {'x': 940.0, 'y': 40.0}},
        {'id': 'review', 'label': 'Advisory design system review', 'kind': 'agent', 'profile': 'feature-ux-designer',
         'instructions': 'Review the design system changes in git diff {{task_baseline}}..HEAD in {{cwd}} '
            '(only design-system/).\n\nRequest: {{task}}\n'
            'Foundation changes: {{build-foundation.outputs.changes}}\n'
            'Component changes: {{build-components.outputs.changes}}\n\n'
            'Deterministic check (valid JSON, required files, usage lines, stale tokens.css, unknown token '
            'references, component files, and contrast for every color that lists its surfaces):\n'
            '{{build-components.outputs.check}}\n\n'
            'Do not repeat what the check covers. Read project/README.md, project/tokens.json, '
            'project/components/bundle.css and the reference component '
            '({{build-foundation.outputs.reference}}) in full, then sample three other components. Judge what a '
            'script cannot: rules that are specific and consistent with the tokens, colors whose "on" lists '
            'miss surfaces they are actually used on, visible focus, components that drift from the reference, '
            'and generic AI styling. Report problems first with file evidence, then polish. Advisory only: do '
            'not edit files or grant approval.',
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['findings', 'polish'],
         'effort': 'medium',
         'position': {'x': 1240.0, 'y': 40.0}},
        {'id': 'acceptance', 'label': 'Acceptance', 'kind': 'human',
         'instructions': 'The design system is ready for your review.\n\n'
            'Worktree: {{cwd}}\nPreview it on the repository\'s Design system page; open design system '
            'tasks there link to their unmerged version.\n\n'
            'Changes:\n{{build-foundation.outputs.changes}}\n{{build-components.outputs.changes}}\n\n'
            'Check:\n{{build-components.outputs.check}}\n\n'
            'Review findings:\n{{review.outputs.findings}}\n\nPolish: {{review.outputs.polish}}\n\n'
            'App follow-ups (not done here):\n{{build-foundation.outputs.app_followups}}\n\n'
            'Reply approved to finish, then merge the worktree, or describe the changes you want.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 1540.0, 'y': 40.0}},
    ],
    'edges': [
        {'id': 'discover-approval', 'from': 'discover', 'to': 'direction-approval', 'relation': 'review',
         'condition': '*', 'note': 'Answers and requested changes return to the direction step'},
        {'id': 'approval-foundation', 'from': 'direction-approval', 'to': 'build-foundation', 'relation': 'handoff',
         'condition': 'approved', 'note': 'Files are written only after the direction is approved'},
        {'id': 'foundation-discover', 'from': 'build-foundation', 'to': 'discover', 'relation': 'handoff',
         'condition': 'blocked', 'note': 'A direction that cannot work goes back through approval'},
        {'id': 'foundation-components', 'from': 'build-foundation', 'to': 'build-components', 'relation': 'handoff',
         'condition': 'done', 'note': 'The writer fills in the remaining components from the reference'},
        {'id': 'components-foundation', 'from': 'build-components', 'to': 'build-foundation', 'relation': 'handoff',
         'condition': 'blocked', 'note': 'A component that needs new tokens goes back to the architect'},
        {'id': 'components-review', 'from': 'build-components', 'to': 'review', 'relation': 'handoff',
         'condition': 'done', 'note': 'One advisory review; findings never trigger repairs'},
        {'id': 'review-acceptance', 'from': 'review', 'to': 'acceptance', 'relation': 'handoff',
         'condition': 'done', 'note': 'The developer decides which findings to fix'},
        {'id': 'acceptance-foundation', 'from': 'acceptance', 'to': 'build-foundation', 'relation': 'handoff',
         'condition': 'changes_requested', 'note': 'Requested fixes return to the architect, who hands component rework to the writer'},
    ],
}
