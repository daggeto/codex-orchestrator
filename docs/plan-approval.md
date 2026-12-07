# Developer plan approval

No built-in workflow uses this approval step now: `feature` is an editable graph
whose plan approval is a human node. The rest of this page describes the step for
workflows that still configure it.

Tasks using this step stop after UX and architecture planning. Open the task page
and review the saved Markdown plan alongside the original request. Edit and save
it, discuss it with the architect, or send feedback to UX or Architect. Sending
to UX reruns UX and architecture; sending to Architect reruns architecture. Both
return to approval. **Approve and implement** authorizes the saved revision and
queues implementation. Other built-in workflows retain their existing behavior.

The reading view shows a short TL;DR for each section, with **Read more** to expand
its implementation details. UX and architecture planning provide explicit summaries
while retaining the complete plan. Older plans and developer edits without TL;DRs
show a short excerpt instead. **Read full plan** opens the original saved Markdown;
editing, approval, and the implementer handoff always use that complete document.
Collapsed details are included in approval. Summaries reset when the revision changes.

Each approval uses the dedicated `PlanApprovalStep` kind. Workflow definitions
configure the author role, contributing output keys, earlier return targets, and
approved next step. Targets must precede the gate. Keep planning agents read-only.
The feature architect consolidates the plan; original UX criteria remain visible
as supporting planning evidence. The approved document supersedes historical
planning drafts in implementation and source review.

Approval state, append-only revisions, discussion, action identities, and checkout
snapshot live in the existing durable workflow checkpoint JSON. No database schema
migration is needed. This uses the same atomic checkpoint persistence as workflow
execution rather than introducing another persistence authority. The task-detail
API adds `plan_approval`; actions use
`POST /api/tasks/{task_id}/plan-approval/actions` with `action`, `approval_id`,
`revision`, and `idempotency_key`. Save adds `markdown`; chat adds `message`;
send_back adds `message` and a configured `target`. Approve adds no content.

An idle approval has no timeout, running agents, or workspace lease. Restarting the
service preserves it. Chat and approval reacquire the normal task workspace lock
and lease. Planning snapshots include existing local edits without committing or
discarding them. Checkout changes trigger a read-only workflow-assistant assessment
under the task lease. Compatible plans can continue a requested approval after a
second checkout check. Technical replanning returns to the Architect and then
requires approval of the new revision. Ambiguous changes retain the plan and show
specific next steps. Older gates that failed before saving their first snapshot
can approve the recovered plan: acceptance captures the current selected checkout,
and execution verifies it again under the workspace lease before implementation.
Tasks awaiting input stay visible beneath their workspace even when its sidebar
group is collapsed. Generic Continue
cannot skip approval. Startup may assess a blocked approval and refresh planning,
but does not approve implementation or replay interrupted mutations. Other
interrupted accepted operations use explicit workflow recovery. Old unfinished feature
runs pass through explicit UX compatibility reassessment and developer approval. Completed historical records stay intact.

## Manual acceptance (not executed during implementation)

1. Submit a feature. Confirm UX and Architect finish and implementation does not
   start. Reload the page and restart the service; the same revision remains pending.
2. Review headings, tables, lists, and code on desktop/mobile in both themes.
   Navigate controls with the keyboard. HTML and unsafe links remain restricted.
   Confirm sections start collapsed with brief summaries; Read more and Read less
   toggle each section independently. Read full plan must include all saved text.
   Check an older plan without TL;DRs and a plan without headings: excerpts and
   expandable details should remain available. After saving a revision, confirm
   the summary view refreshes and approval still passes all collapsed details.
3. Edit and preview the draft. Save it, then discuss a change. Confirm discussion
   cannot approve, and the original request and revision history remain available.
4. Send feedback to UX, then separately to Architect. Confirm the expected agents
   rerun and each path returns to approval with a new revision.
5. Open two tabs. Save in one and submit an old revision in the other. Confirm the
   stale action is rejected and its local draft is retained. Retry a failed request.
6. Approve the saved plan. Confirm implementation starts once with the approved
   text, and review receives that text. Confirm Continue cannot bypass the gate.
7. While waiting, change the checkout. Confirm approval invokes the assistant and
   task history shows its assessment. Compatible changes may continue approval;
   technical plan changes return to planning and fresh approval. Change files during
   assessment and confirm implementation does not start. Exercise merge reservations, cancellation during chat,
   malformed author responses, and service interruption during queued actions.
8. Confirm backend-feature and ui-small do not acquire an approval gate.

Automated regression cases are in `tests/test_plan_approval.py`. They have not been
run. Tests, typecheck, build, and browser acceptance require a separate explicit
request under repository instructions. Install updated web dependencies before
running the frontend, including the Markdown table plugin.

Feature planning now records specialist applicability before UX input. Full interface planning, focused UX-agent consultation and justified exemptions all lead to technical planning and the existing developer approval gate. Saved checkpoints continue at their recorded step; completed planning is not replayed solely to add applicability.

Final validation separates dependency installation from source repair. Setup may
install declared dependencies in checkout-local ignored environments, but must
preserve source, manifests and lockfiles. When setup or QA reports an in-scope
source, manifest or lockfile change is needed, the implementer receives a repair
assignment under the existing limit of three repairs per accepted cycle. A new
commit and fresh source approval are required before preparation and authorized
QA resume. External restrictions and approval denials remain blockers.

Saved validation stops retain their evidence. After the updated backend is loaded,
explicit Continue starts a fresh bounded cycle and reassesses setup using the new
report contract. No automatic continuation, service restart or publication is
introduced. Older reports without a blocker classification remain blockers until
reassessed; they are not inferred to authorize source edits. Continue retains the
previous setup diagnosis and QA report as context for that reassessment, while
requiring fresh checks for the new attempt. Source repairs use a fresh implementer
conversation with explicit permission to edit in-scope manifests and lockfiles,
so setup-only restrictions do not carry into the repair assignment.

Manual validation for this recovery: use an isolated task checkout with an
undeclared dependency needed by typecheck. Confirm setup reports
`blocker_kind: source_change` without editing files, implementation commits the
manifest and lockfile repair, review approves the new commit, and preparation
runs before fresh authorized QA. Also check a QA-reported source-change blocker,
an ordinary missing installed dependency, an external installation restriction,
and exhaustion of the existing repair limit. Do not run these checks where task
or repository policy prohibits them.

Regression cases for setup and QA routing, saved-stop recovery, external blockers,
repair limits and missing repair commits are in `tests/test_validation_recovery.py`.
They have not been run in this implementation session.
## UX evidence prerequisites

Feature approval also validates the current versioned UX artifact and the draft's
`architecture_mapping` record. Saving or discussing an incomplete draft remains
allowed. Approval identifies missing criterion IDs and retains the draft so it can
be corrected or sent back through the existing planning controls. Approved changes
retain criterion IDs, reasons and prior statements. Approval and subsequent source
assignments must agree on both artifact identity and draft revision.

Known policy-zero continuations with retained implementation receive explicit UX
reassessment, planning and fresh developer approval before source review. This
preserves existing commits and drafts without repeating implementation. Unsupported
versions stop rather than inventing evidence. See [UX quality gates](ux-quality-gates.md).
