"""MVP planning and implementation with a single, non-blocking source report."""
from __future__ import annotations

from orchestrator.workflows.engine import Workflow
from orchestrator.workflows.merge_request import PrepareWorktreeStep
from orchestrator.workflows.plan_approval import PLAN_READING_FORMAT, PlanApprovalStep
from orchestrator.workflows.steps import AssignStep, Step, StepResult, task_snapshot

MANUAL_ONLY = (
    '\nDo not run tests, typecheck, lint, builds, browser checks, or install dependencies. '
    'Manual acceptance is pending. Do not push, publish, merge, or restart services.'
)
MVP_BRIEF = (
    'Define one real end-to-end MVP slice using existing patterns. Include essential '
    'failure handling, numbered acceptance criteria, exclusions, disclosed shortcuts '
    'and deferred improvements. Mocks or disposable shortcuts must be explicitly '
    'disclosed for developer approval. Keep the plan concise and source-grounded. '
    'Do not make optional polish or future extensibility prerequisites. '
    'Do not edit files.\nRequest: {task_description}\nCheckout: {cwd}\n'
)
ADVISORY_REVIEW = (
    'You provide one advisory source review for feature-lite. Inspect the committed '
    'task diff and relevant dependencies for correctness, security, data loss, '
    'regressions and usability against the approved MVP criteria. Report broken '
    'criteria and serious risks first, with file/line evidence and impact. Separate '
    'polish and future improvements. Do not grant or deny approval, use approval '
    'markers, edit files, request specialist consultation, or initiate repairs. '
    'All findings are unresolved follow-up work for the developer to select.'
) + MANUAL_ONLY


class LiteImplementation(AssignStep):
    async def execute(self, ctx):
        result = await super().execute(ctx)
        if result.success and result.output[self.output_key].strip().splitlines()[-1:] != ['FEATURE_LITE_DELIVERED']:
            return StepResult(False, output=result.output,
                              error='Implementation did not confirm delivery; inspect its report before retrying.')
        return result


class LiteSummary(Step):
    async def execute(self, ctx):
        v = ctx.variables
        try:
            if not v.get('implementation') or not v.get('advisory_report', '').strip():
                raise ValueError('Implementation and advisory review reports are required')
            head = await task_snapshot(ctx, committed_only=True)
            if not head or head != v.get('advisory-review_commit') or head != v.get('task_commit'):
                raise ValueError('Task commit changed; advisory report is stale')
        except (ValueError, OSError, RuntimeError) as exc:
            return StepResult(False, error=str(exc))
        report = v['implementation'].rstrip().removesuffix('FEATURE_LITE_DELIVERED').rstrip()
        return StepResult(True, output={'summary': '\n\n'.join([
            'Implementation delivered; manual acceptance pending.', report,
            'Advisory source review (findings remain unresolved):\n' + v['advisory_report'],
            'Source approval was not requested. Automated checks and browser acceptance were not performed. '
            'Use the manual acceptance steps in the implementation report. '
            'Choose any follow-up fixes explicitly; no repairs or publication were started.',
        ])}, next_step='__end__')


def feature_lite_workflow():
    return Workflow(
        name='feature-lite',
        description='MVP: UX brief → technical plan → developer approval → implement → one advisory review → manual acceptance; local only',
        initial_variables={'_requires_plan_approval': True},
        role_overrides={'reviewer': {'system_prompt': ADVISORY_REVIEW, 'sandbox': 'read-only'}},
        steps=[
            PrepareWorktreeStep(step_id='prepare-worktree', name='Prepare Task Worktree'),
            AssignStep(step_id='ux-assess', name='MVP UX Brief', role='senior-ux-designer',
                       message_template=MVP_BRIEF + 'Own the user flow and experience criteria. '
                       'For backend work describe relevant user impact without inventing UI work.'
                       + MANUAL_ONLY + PLAN_READING_FORMAT, output_key='ux_assessment'),
            AssignStep(step_id='plan', name='MVP Technical Plan', role='architect',
                       message_template=MVP_BRIEF + 'UX brief: {ux_assessment}\n'
                       'Consolidate UX decisions into a feasible technical plan with contracts, '
                       'data changes, essential safety constraints and manual acceptance steps. '
                       'Respect the original request and identify any deviations.'
                       + MANUAL_ONLY + PLAN_READING_FORMAT, output_key='plan'),
            PlanApprovalStep(step_id='plan-approval', name='Developer Plan Approval',
                             author_role='architect', sources=['ux_assessment', 'plan'],
                             targets={'ux-assess': 'UX planning', 'plan': 'Architect'}, next_step='implement'),
            LiteImplementation(step_id='implement', name='MVP Implementation', role='implementer',
                message_template='Implement the approved MVP slice once using existing patterns. '
                'Request: {task_description}\nUX brief: {ux_assessment}\nTechnical plan: {plan}\n'
                'Preserve unrelated edits and commit all task changes in the selected checkout. '
                'If unable to deliver, explain the blocker without claiming delivery. '
                'Report the commit, built behavior, exclusions, shortcuts, checks not run, '
                'and short manual acceptance steps including essential failure cases. '
                'Do not silently expand scope. When delivered, end with a standalone '
                'FEATURE_LITE_DELIVERED line.' + MANUAL_ONLY, output_key='implementation'),
            AssignStep(step_id='advisory-review', name='Advisory MVP Review', role='reviewer',
                message_template=ADVISORY_REVIEW + '\nRequest: {task_description}\n'
                'UX brief: {ux_assessment}\nTechnical plan: {plan}\nImplementation: {implementation}\n'
                'Inspect git diff {task_baseline}..HEAD in {cwd}.',
                output_key='advisory_report', stable_snapshot=True),
            LiteSummary(step_id='done', name='Manual Acceptance Handoff'),
        ],
    )
