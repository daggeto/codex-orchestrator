"""Bounded local changes with reviewer explanations when repairs are exhausted."""
from __future__ import annotations

import re

from orchestrator.workflows.steps import AssignStep, Step, StepResult
from orchestrator.workflows.scope import SCOPE_PROPOSAL_INSTRUCTIONS, extract_proposals


MAX_SOURCE_REVISIONS = 10
REVISION_REVIEW_INSTRUCTIONS = (
    "\nSource revision round: {source_revision_count} of 10 (0 is the initial implementation). "
    "For any blocking finding, explain the concrete defect with file and line evidence, its root "
    "cause, whether this task introduced it or it already exists on the base commit {task_baseline} "
    "(pre-existing issues do not block unless the task makes them worse), the developer impact, "
    "and the required fix. On round 10, if you cannot approve, include a concise "
    "explanation for the developer of why the issue remains unresolved after the revisions. "
    "Use the available revision history to distinguish recurring findings from newly found "
    "issues; do not invent causes when the evidence is insufficient. If the decision is "
    "unclear, explain what information prevents approval. This explanation will be shown "
    "to the developer when the workflow stops.\n"
    "Revision churn: when requesting changes, check whether this round's blocking finding "
    "is new, was introduced by the previous revision's own fix in the same code area, and "
    "the two rounds before it followed the same pattern (three consecutive rounds). If so, "
    "the approach is not converging: explain the design change that would resolve the whole "
    "class of findings, then put a standalone " + "REVISION_CHURN line immediately before the "
    "final decision line. Do not use that marker for recurring, unrelated, or first-time findings."
)
REVISION_CHURN_MARKER = re.compile(r"(?m)^[ \t]*REVISION_CHURN[ \t]*\r?$")


def source_revision_failure(ctx, decision_keys):
    """Surface the blocking agents' own findings in the saved developer report."""
    reports = []
    for key in decision_keys:
        if ctx.variables.get(key) == "approved":
            continue
        namespace = key.removesuffix("_decision")
        label = "UX reviewer (senior-ux-designer)" if namespace == "ux_review" else "Reviewer"
        feedback = ctx.variables.get(f"{namespace}_text", "").strip()
        decision = ctx.variables.get(key, "missing")
        reports.append(
            f"{label} ({decision}):\n" + (feedback or
            "No explanation was returned by this agent. Approval is missing; inspect its transcript.")
        )
    reason = (
        f"Review remains unresolved after {MAX_SOURCE_REVISIONS} revision rounds. "
        "The blocking agents reported:\n\n" + "\n\n".join(reports)
    )
    return StepResult(success=False, output={"summary": reason, "checkpoint_reason": reason}, error=reason)


class SmallChangeRevisionGate(Step):
    async def execute(self, ctx):
        count = ctx.variables.get("source_revision_count", 0)
        review = ctx.variables.get("review_text", "")
        if count >= 3 and REVISION_CHURN_MARKER.search(review):
            reason = (
                f"Review is not converging after {count} revision rounds: each fix introduced a new "
                "blocking finding in the same code area. Decide on a design change before revising "
                "again. The reviewer reported:\n\n" + review.strip()
            )
            return StepResult(success=False, output={"summary": reason, "checkpoint_reason": reason}, error=reason)
        if count >= MAX_SOURCE_REVISIONS:
            return source_revision_failure(ctx, ["review_decision"])
        return StepResult(success=True, output={"source_revision_count": count + 1}, next_step="revise")


SMALL_CHANGE_INSTRUCTIONS = """Inspect only the request's direct dependencies, then make the smallest safe change.
Reuse existing UI patterns and contracts. Do not add unrelated hardening or refactoring.
Keep one clear outcome with straightforward acceptance criteria, a localized change
using existing patterns and contracts, and a diff one reviewer can assess comfortably.
More than five implementation files is a scope checkpoint, not a hard limit: explain
why the work remains small and continue if these conditions hold. File count alone
must not trigger escalation. Apply this guidance to the full task diff, including revisions.
Before editing, stop if this needs a schema migration, a new background service or
recovery system, a substantial public contract or architectural change, or broader
dependencies or separate design decisions that break the small-task conditions.
Explain the blocker, the smallest safe alternative, and the larger proposal.
End that response with a standalone SCOPE_ESCALATION line. Never silently expand scope.
Follow repository validation policy. Add or run tests only when authorized; report
unperformed checks and concise manual acceptance steps. Do not start testing loops.
Use targeted reads and concise deliverables; avoid repeating source dumps or plans.
Commit only task changes in the selected checkout. Do not push, publish, or merge.
If implemented, report the commit, affected files, checks actually run, and pending
validation, then end with a standalone SMALL_CHANGE_READY line.""" + "\n\n" + SCOPE_PROPOSAL_INSTRUCTIONS


async def decide_scope(ctx, where, report, suggestions, *, during_validation=False):
    """Ask the person about a scope escalation. Returns outputs to save, or None to stop as before."""
    from orchestrator.workflows.decisions import SPLIT, scope_decision, start_split_task
    decision = await scope_decision(ctx, where, report, during_validation=during_validation)
    if not decision:
        return None
    if decision['choice'] == SPLIT:
        try:
            decision['task_id'] = await start_split_task(ctx, decision, suggestions)
        except (ValueError, LookupError, OSError, RuntimeError) as exc:
            decision['split_error'] = str(exc)
        if not decision.get('task_id'):
            decision['split_error'] = decision.get('split_error') or 'No active repository Main workspace to start it from.'
    await ctx.persist()
    return {'scope_decisions': ctx.variables['scope_decisions']}


class SmallChangeAssignment(AssignStep):
    """Shared UX prerequisites apply before edits; scope/completion markers follow mapping."""

    async def execute(self, ctx):
        result = await super().execute(ctx)
        if not result.success:
            text = str(result.output.get(self.output_key) or '')
            if result.output.get('ux_gate_failure') and re.search(r"(?m)^SCOPE_ESCALATION\s*$", text):
                # Under the UX policy an escalation arrives as a gate stop; it is still the person's decision.
                decided = await decide_scope(ctx, 'The implementer', text, result.output.get('scope_suggestions') or [])
                if decided:
                    output = {k: v for k, v in result.output.items() if k != 'ux_gate_failure'}
                    output.update(decided, scope_suggestions=[], scope_suggestions_error='')
                    return StepResult(True, output=output, next_step=self.step_id)
            return result
        text = result.output[self.output_key]
        escalated = re.search(r"(?m)^SCOPE_ESCALATION\s*$", text)
        ready = text.strip().splitlines()[-1:] == ["SMALL_CHANGE_READY"]
        if escalated or not ready:
            # Clear an earlier split before considering a new assignment report.
            result.output['scope_suggestions'] = []
            result.output['scope_suggestions_error'] = ''
            if escalated:
                record = await ctx.store.get_workflow_run(ctx.run_id)
                try:
                    result.output['scope_suggestions'] = extract_proposals(text, record.workflow_name)
                except (ValueError, TypeError, AttributeError) as exc:
                    result.output['scope_suggestions_error'] = str(exc)
                decided = await decide_scope(ctx, 'The implementer', text, result.output['scope_suggestions'])
                if decided:
                    # A scope escalation is the person's decision, not a failure: run again with it.
                    result.output.update(decided, scope_suggestions=[], scope_suggestions_error='')
                    result.next_step = self.step_id
                    return result
            result.output["checkpoint_reason"] = (
                "This request exceeds the selected workflow. Review the proposed task split below."
                if escalated else "Implementation did not confirm completion; inspect its report before restarting."
            )
            result.next_step = "checkpoint"
        return result


class SmallChangeCheckpoint(Step):
    """Stop without interpreting a request for more steps as permission to expand."""

    async def execute(self, ctx):
        reason = ctx.variables.get("checkpoint_reason") or (
            "The task stopped without a completion report. Inspect the latest agent feedback."
        )
        return StepResult(success=False, output={"summary": reason}, error=reason)


class SmallChangeSummary(Step):
    """Use existing deliverables instead of invoking another model to summarize."""

    async def execute(self, ctx):
        report = ctx.variables["implementation"]
        report = report.removesuffix("SMALL_CHANGE_READY").rstrip()
        return StepResult(success=True, output={
            "summary": report + "\n\nSource review approved. Publication disabled. "
            "Browser acceptance remains pending.\nFinal validation: " + ctx.variables.get("validation_summary", "Not performed")
        }, next_step="__end__")
