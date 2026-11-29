"""Feature-specific planning, selective consultation, and completion reporting."""

import json
from orchestrator.workflows.steps import AssignStep, ReviewStep, Step, StepResult, task_snapshot, review_marker


def has_marker(text, marker):
    return marker in {line.strip() for line in text.splitlines()}


class FeatureApplicabilityStep(AssignStep):
    async def execute(self, ctx):
        from orchestrator.workflows.feedback import validate_routing
        routing = ctx.variables.get('routing')
        if routing is None:
            result = await super().execute(ctx)
            if not result.success:
                return result
            try:
                routing = validate_routing(json.loads(result.output[self.output_key]))
            except (ValueError, TypeError) as exc:
                return StepResult(False, error='Invalid applicability assessment: ' + str(exc))
        else:
            try:
                routing = validate_routing(routing)
            except ValueError as exc:
                return StepResult(False, error=str(exc))
        output = {'routing': routing, 'ux_mode': routing['ux_mode']}
        if routing['ux_mode'] == 'none':
            output['ux_assessment'] = 'UX exemption: ' + routing['rationale']
            return StepResult(True, output=output, next_step='plan')
        return StepResult(True, output=output)


class UXPlanStep(AssignStep):
    ux_kind = "plan"

    async def execute(self, ctx):
        if ctx.variables.get('ux_mode') == 'consultation':
            import copy
            assignment = copy.copy(self)
            assignment.message_template = (
                'Provide focused specialist advice on improving UX agents and workflow instructions. '
                'Do not design application pages. Identify prompt weaknesses, concrete quality criteria, '
                'handoffs and exemptions. Preserve approved scope and reviewer authority. '
                'Cite source; distinguish findings from unverified usability.\nRequest: {task_description}\nCheckout: {cwd}')
            result = await AssignStep.execute(assignment, ctx)
        else:
            result = await super().execute(ctx)
        if result.success:
            from orchestrator.workflows.ux_contract import workflow_kind
            if workflow_kind(ctx) == 'ui-small' and ctx.variables.get('_ux_resume_review'):
                result.next_step = 'review'
                result.output['_ux_resume_review'] = None
            result.output["ux_final_required"] = has_marker(
                result.output[self.output_key], "FINAL_UX_REVIEW_REQUIRED")
        return result


class FeatureReviewStep(ReviewStep):
    """Consult specialists for material deviations, never for routine corrections."""

    consultation_routes = {"CONSULT_UX": "ux-consult", "CONSULT_ARCHITECT": "architect-consult"}

    async def execute(self, ctx):
        result = await super().execute(ctx)
        if not result.success:
            return result
        text = result.output["review_text"]
        final = review_marker(text)
        routes = self.consultation_routes
        if final in routes:
            # Decisions and consultation requests are mutually exclusive.
            if any(has_marker(text, marker) for marker in ("APPROVED", "CHANGES_REQUESTED")):
                return StepResult(success=False, output=result.output, error="Reviewer mixed a decision with a consultation request")
            key = routes[final] + "_commit"
            commit = result.output.get("review_commit")
            if key in ctx.variables and ctx.variables[key] == commit:
                return StepResult(success=False, output=result.output, error="Specialist already consulted for this commit; reviewer must decide using the saved advice")
            if ctx.variables.get('_ux_policy_version'):
                from orchestrator.workflows.ux_contract import parse_ux_record
                mapping = parse_ux_record(text, 'review_mapping')
                result.output['ux_contract']['pending_consultation'] = {
                    'question': mapping['question'], 'criterion_ids': mapping['criterion_ids'],
                    'source_commit': commit, 'plan_id': result.output['ux_contract'].get('active_plan_id'),
                    'route': routes[final]}
            result.output.update({"review_decision": "consultation_required"})
            result.next_step = routes[final]
        elif result.output["review_decision"] == "unclear":
            return StepResult(success=False, output=result.output, error="Reviewer must end with APPROVED, CHANGES_REQUESTED, CONSULT_UX, or CONSULT_ARCHITECT; no implementation revision was requested")
        if has_marker(text, "FINAL_UX_REVIEW_REQUIRED"):
            result.output["ux_final_required"] = True
        return result


class FeatureSummaryStep(Step):
    """Compile saved evidence without another architecture or review assignment."""

    async def execute(self, ctx):
        v = ctx.variables
        try:
            if v.get("review_decision") != "approved":
                raise ValueError("Code review approval is required before completion")
            head = await task_snapshot(ctx)
            if head and head != v.get("review_commit"):
                raise ValueError("Task commit changed since code review; completion report is stale")
        except (OSError, RuntimeError, ValueError) as exc:
            return StepResult(success=False, error=str(exc))
        sections = ["Code review approved the implementation.", v["implementation"],
                    "Code review:\n" + v["review_text"]]
        for key, label in (("ux_consultation", "UX consultation"),
                           ("architecture_consultation", "Architecture consultation"),
                           ("ux_report_text", "Final UX report (advisory; no revision cycle)")):
            if v.get(key):
                sections.append(label + ":\n" + v[key])
        if v.get("ux_followups"):
            sections.append("UX follow-up work to schedule (" + str(len(v["ux_followups"])) + "):\n" + "\n".join(
                f"- [{f.get('priority', 'P?')}] {f.get('criterion', '')} {f['issue']}"
                + (f" ({f['location']})" if f.get('location') else "") + (f" Fix: {f['fix']}" if f.get('fix') else "")
                for f in v["ux_followups"]))
        if v.get("ux_report_status") == "unavailable":
            sections.append("Final UX report was selected but unavailable; advisory UX assessment remains outstanding.")
        elif not v.get("ux_report_text"):
            sections.append("Final UX report was not selected for this task.")
        if v.get("validation_summary"):
            sections.append("Final automated checks:\n" + v["validation_summary"])
        sections.append("Validation: source approval does not establish automated or browser acceptance. "
                        "Checks actually run and outstanding validation are recorded in the implementation and review reports. "
                        "UX findings above remain follow-up work; they were not automatically fixed.")
        return StepResult(success=True, output={"summary": "\n\n".join(sections)})
