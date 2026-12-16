"""Seed for the editable feature graph: UX brief, technical plan, developer approval,
implementation with cross-family code review, automated checks, an advisory UX
review and human acceptance. Local only; publish afterwards with pr-completion.

Models alternate between families so no author approves its own work:
Claude (feature-ux-designer) writes the UX brief, Codex (architect) turns it into a
plan, Codex (implementer) builds it, Claude (feature-reviewer) approves the code,
Codex (qa) runs the checks and Claude reviews the experience at the end.
"""
from __future__ import annotations

from orchestrator.workflows.handoff import HOW_TO_RUN_INSTRUCTIONS, HOW_TO_RUN_SECTION

FEATURE_WORKFLOW = 'feature'

NO_EDITS = '\n\nDo not edit files, run checks, push, publish, merge or restart services.'
REVISION = ('\n\nIf this is a revision, address the latest upstream results first '
            '(reviewer findings, failed checks or developer acceptance feedback).')

FEATURE_GRAPH = {
    'name': FEATURE_WORKFLOW,
    'description': 'Feature: Claude UX brief, Codex plan, developer approval, Codex implementation '
                   'reviewed by Claude, automated checks, advisory UX review, then human acceptance. '
                   'Local only; publish with pr-completion.',
    'entry': 'ux',
    'max_iterations': 60,
    'prepare_worktree': True,
    'nodes': [
        {'id': 'ux', 'label': 'UX Brief', 'kind': 'agent', 'profile': 'feature-ux-designer',
         'instructions': 'Plan the user experience before technical planning.\n\n'
            'Request: {{task}}\nCheckout: {{cwd}}\nDesign folder: {{design_file}}\n\n'
            'Trace the affected screens and the API response shapes they render. Define the smallest '
            'practical user flow, its states and recovery, accessibility, and numbered observable UX '
            'acceptance criteria with file:line evidence. Separate source findings from assumptions. '
            'For backend-only work, give a brief applicability assessment and user impact without '
            'inventing UI work.\n\n'
            'If a design folder is named, work in design folder mode: read it as direction, not '
            'source. Put the spec the architect needs in design_spec in codebase terms only: each '
            'screen and element mapped to an existing component or pattern (file:line), design '
            'tokens mapped to existing project tokens, exact copy, and the states and behaviors you '
            'added where the design is silent. Never include HTML or CSS from the design. Otherwise '
            'set design_spec to "No design folder provided."' + NO_EDITS,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['user_flow', 'experience_criteria', 'design_spec'],
         'position': {'x': 40.0, 'y': 40.0}},
        {'id': 'plan', 'label': 'Technical Plan', 'kind': 'agent', 'profile': 'architect',
         'instructions': 'Design the technical implementation supporting the UX brief.\n\n'
            'Request: {{task}}\nCheckout: {{cwd}}\n\n'
            'UX brief: {{ux.summary}}\nUser flow: {{ux.outputs.user_flow}}\n'
            'UX criteria: {{ux.outputs.experience_criteria}}\n'
            'Design spec: {{ux.outputs.design_spec}}\n\n'
            'When a design spec is provided, treat it as direction: plan with the existing '
            'components, tokens and patterns it maps to, never recreate the design\'s markup or '
            'raw values, and treat design deviations like request deviations.\n\n'
            'Specify files, data models, API and protocol contracts, ownership, persistence, security '
            'and concurrency invariants. Trace every affected entry point, including continuation, '
            'restart, archive, cleanup and legacy paths. Verify external contracts from installed '
            'schemas or authoritative docs. For async operations define operation identity and '
            'terminal outcomes across delayed success or failure, reloads and multiple tabs. '
            'Consolidate the UX decisions into numbered technical acceptance criteria, list '
            'assumptions and explicit deviations from the request, and explain UX recommendations '
            'you do not adopt. Do not redesign the experience.\n\n'
            'If this is a revision, address the developer\'s plan feedback or the implementer\'s '
            'blocker in the upstream results first.' + NO_EDITS,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['directions', 'affected_files', 'acceptance_criteria', 'deviations'],
         'position': {'x': 340.0, 'y': 40.0}},
        {'id': 'plan-approval', 'label': 'Developer Plan Approval', 'kind': 'human',
         'instructions': 'The feature plan is ready for your approval.\n\n'
            'UX criteria:\n{{ux.outputs.experience_criteria}}\n\n'
            'Technical acceptance criteria:\n{{plan.outputs.acceptance_criteria}}\n\n'
            'Deviations from the request: {{plan.outputs.deviations}}\n\n'
            'Reply approved to start implementation, or describe the changes you want and the '
            'architect will revise the plan.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 640.0, 'y': 40.0}},
        {'id': 'implement', 'label': 'Implementation', 'kind': 'agent', 'profile': 'implementer',
         'instructions': 'Implement the approved plan and the original request in {{cwd}}.\n\n'
            'Request: {{task}}\n\nUX brief: {{ux.summary}}\n'
            'UX criteria:\n{{ux.outputs.experience_criteria}}\n\n'
            'Design spec:\n{{ux.outputs.design_spec}}\n\n'
            'The design spec is direction: build it with the project\'s existing components, '
            'tokens and code patterns it names. Do not copy markup, class names, inline styles or '
            'raw colors and sizes from the design.\n\n'
            'Plan:\n{{plan.outputs.directions}}\n\n'
            'Technical acceptance criteria:\n{{plan.outputs.acceptance_criteria}}' + REVISION + '\n\n'
            'Resolve each finding\'s underlying invariant, not just its reported symptom. Map acceptance '
            'criteria to the implementation and explain deviations. Preserve unrelated edits and commit '
            'all task changes on the selected branch; uncommitted code is not completion. Respect '
            'repository validation rules: a later step runs the repository\'s tests, typecheck and lint. '
            'Do not push or open a PR/MR. If the plan cannot work, return blocked with the concrete '
            'blocker and do not claim delivery.' + HOW_TO_RUN_INSTRUCTIONS,
         'allowed_statuses': ['done', 'blocked'],
         'outputs': ['changes', 'criteria_mapping', 'checks_run', 'known_issues', 'how_to_run'],
         # Feature work is the expensive part to redo, so it gets the deeper pass.
         'effort': 'high',
         'position': {'x': 940.0, 'y': 40.0}},
        {'id': 'review', 'label': 'Code Review', 'kind': 'agent', 'profile': 'feature-reviewer',
         'instructions': 'Review the committed implementation against the request and both plans.\n\n'
            'Request: {{task}}\n\nUX criteria:\n{{ux.outputs.experience_criteria}}\n\n'
            'Technical acceptance criteria:\n{{plan.outputs.acceptance_criteria}}\n\n'
            'Reported changes: {{implement.outputs.changes}}\n'
            'Criteria mapping: {{implement.outputs.criteria_mapping}}\n\n'
            'Inspect git diff {{task_baseline}}..HEAD in {{cwd}}. Check every applicable UX and '
            'technical criterion. Return approved, or changes_requested with all required fixes '
            '(file:line, impact, fix). Return escalate only for a material architecture decision the '
            'plan does not settle, and put the exact question in summary. Architect advice, when '
            'present, is in the upstream results: use it and do not escalate the same question again.',
         'allowed_statuses': ['approved', 'changes_requested', 'escalate', 'blocked'],
         'outputs': ['findings', 'manual_checks'],
         'position': {'x': 1240.0, 'y': 40.0}},
        {'id': 'architect-consult', 'label': 'Architecture Consultation', 'kind': 'agent', 'profile': 'architect',
         'instructions': 'Answer the code reviewer\'s architecture question. The question is the '
            'reviewer\'s summary in the upstream results.\n\n'
            'Request: {{task}}\nPlan:\n{{plan.outputs.directions}}\n\n'
            'Inspect only the code the question concerns (git diff {{task_baseline}}..HEAD -- <paths> '
            'in {{cwd}}). Give a scoped technical decision, the affected contracts and invariants, and '
            'acceptance criteria. Do not redesign UX or start another cycle; the reviewer owns the '
            'next decision.' + NO_EDITS,
         'allowed_statuses': ['done'],
         'outputs': ['decision', 'acceptance_criteria'],
         'fresh_thread': True,
         'position': {'x': 1240.0, 'y': 240.0}},
        {'id': 'checks', 'label': 'Automated Checks', 'kind': 'agent', 'profile': 'qa',
         'fresh_thread': True,
         'instructions': 'Run the final automated checks for the approved commit in {{cwd}}.\n\n'
            'Request: {{task}}\nChecks the implementer reported: {{implement.outputs.checks_run}}\n\n'
            'First prepare this checkout for the checks: install missing declared dependencies with the '
            'repository setup commands (make help lists them) into checkout-local ignored directories '
            'such as .venv and node_modules, from existing lockfiles. Never reuse or modify another '
            'checkout\'s environment, and confirm Python imports resolve to this checkout. Then run the '
            'repository-defined tests, typecheck and lint that apply to the changed files, once. Do not '
            'edit source, manifests, lockfiles or tracked files, and do not perform browser acceptance. '
            'Report each command with passed, failed, skipped or blocked.\n\n'
            'Return done when everything applicable passes, or when the repository forbids running '
            'checks (list them as not run). Return changes_requested with failing commands, output '
            'excerpts and the likely cause when source or tests fail; the implementer fixes them and '
            'the reviewer approves again. Return blocked for missing tools, permissions or '
            'infrastructure.',
         'allowed_statuses': ['done', 'changes_requested', 'blocked'],
         'outputs': ['commands', 'not_run'],
         'position': {'x': 1540.0, 'y': 40.0}},
        {'id': 'ux-review', 'label': 'UX Review (Advisory)', 'kind': 'agent', 'profile': 'feature-ux-designer',
         'instructions': 'Write one advisory UX review of the approved, checked implementation.\n\n'
            'Request: {{task}}\nDesign folder: {{design_file}}\n'
            'UX criteria:\n{{ux.outputs.experience_criteria}}\n\n'
            'Design spec:\n{{ux.outputs.design_spec}}\n\n'
            'When a design folder is named, also rate fidelity to the design\'s intent (hierarchy, '
            'content, copy, states) and the use of project components and tokens, not pixel '
            'parity. Flag markup or raw values copied from the design, and list visual differences '
            'the developer should confirm in the browser.\n\n'
            'Start from git diff --stat {{task_baseline}}..HEAD in {{cwd}}, then read only the UI files '
            'and API types the criteria concern. Rate every criterion as met, partly met or not met '
            'with file:line evidence. List remaining issues as prioritized follow-ups with the fix, and '
            'name what the developer should check in the browser. If the brief found no interface '
            'impact, say so in one sentence. Findings are advisory and do not start another cycle.'
            + NO_EDITS,
         'allowed_statuses': ['done'],
         'outputs': ['criteria_ratings', 'followups', 'browser_checks'],
         'effort': 'medium',
         'position': {'x': 1840.0, 'y': 40.0}},
        {'id': 'acceptance', 'label': 'Developer Acceptance', 'kind': 'human',
         'instructions': 'The feature passed code review and automated checks and is ready for your acceptance.\n\n'
            + HOW_TO_RUN_SECTION +
            'Worktree: {{cwd}}\n\n'
            'Reported changes: {{implement.outputs.changes}}\n'
            'Known issues: {{implement.outputs.known_issues}}\n\n'
            'Reviewer manual checks: {{review.outputs.manual_checks}}\n'
            'Checks: {{checks.outputs.commands}}\nNot run: {{checks.outputs.not_run}}\n\n'
            'UX ratings (advisory): {{ux-review.outputs.criteria_ratings}}\n'
            'UX follow-ups: {{ux-review.outputs.followups}}\n'
            'Browser checks: {{ux-review.outputs.browser_checks}}\n\n'
            'Reply approved to finish, or describe the fixes you want and the implementer will make '
            'them before review and checks run again. Nothing is merged, published or restarted '
            'automatically; run pr-completion to publish.',
         'allowed_statuses': ['approved', 'changes_requested'],
         'outputs': [], 'position': {'x': 2140.0, 'y': 40.0}},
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
        {'id': 'implement-review', 'from': 'implement', 'to': 'review', 'relation': 'review', 'condition': '*',
         'note': 'Requested changes return to the implementer'},
        {'id': 'review-consult', 'from': 'review', 'to': 'architect-consult', 'relation': 'handoff',
         'condition': 'escalate', 'note': 'Only for a material architecture decision'},
        {'id': 'consult-review', 'from': 'architect-consult', 'to': 'review', 'relation': 'handoff',
         'condition': 'done', 'note': 'The reviewer decides using the advice'},
        {'id': 'review-checks', 'from': 'review', 'to': 'checks', 'relation': 'handoff', 'condition': 'approved',
         'note': 'Checks run on the approved commit'},
        {'id': 'checks-implement', 'from': 'checks', 'to': 'implement', 'relation': 'handoff',
         'condition': 'changes_requested', 'note': 'Failures return to the implementer, then review again'},
        {'id': 'checks-ux', 'from': 'checks', 'to': 'ux-review', 'relation': 'handoff', 'condition': 'done',
         'note': 'One advisory UX pass on the checked commit'},
        {'id': 'ux-acceptance', 'from': 'ux-review', 'to': 'acceptance', 'relation': 'handoff',
         'condition': 'done', 'note': 'The developer decides which findings to fix'},
        {'id': 'acceptance-implement', 'from': 'acceptance', 'to': 'implement', 'relation': 'handoff',
         'condition': 'changes_requested', 'note': 'Requested fixes return to the implementer'},
    ],
}

# Screenshots of the checked commit go to the UX review (workflows/capture.py).
from orchestrator.workflows.capture import insert_capture  # noqa: E402

insert_capture(FEATURE_GRAPH, 'checks', 'ux-review')
next(n for n in FEATURE_GRAPH['nodes'] if n['id'] == 'capture')['instructions'] = (
    'The screens and states the UX criteria and the changed UI files concern.\n\n'
    'UX criteria:\n{{ux.outputs.experience_criteria}}')

# Failures that also fail on the base commit do not block (workflows/baseline.py).
from orchestrator.workflows.baseline import adopt as _adopt_baseline  # noqa: E402

_adopt_baseline('feature', FEATURE_GRAPH)

# UX, screenshot and escalation steps a task can skip through its lanes (workflows/lanes.py).
from orchestrator.workflows.lanes import apply_conditions  # noqa: E402

apply_conditions('feature', FEATURE_GRAPH)
