# UX quality gates

UI work must receive concrete UX planning or a source-supported exemption before
source edits. These gates improve repository-owned agents and workflows. They do
not redesign Orch pages or authorize browser checks, publication, installations,
service operations or changes to global configuration.

`feature` is an editable graph outside these versioned gates: its UX brief, plan
approval, review and advisory UX review are graph nodes. When the task names a
design folder, the UX nodes take their direction from that design instead of
inventing one, and map it onto existing components (see [Design files](design-files.md)). `ui-small` keeps its compact UX brief and reviewer cycle, without adding
architecture or developer approval. `small-change` adds a read-only reviewer
applicability assessment after checkout preparation. Feedback implementation places
that assessment after its planner handoff; planner directions cannot expand the
approved brief. Bugfix assesses after investigation, and backend-feature after
architecture. PR completion assesses before its first source repair; monitoring
and publication alone do not introduce retrospective UX planning.

An exemption identifies the affected source and explains why the request changes
no material user goal, action, information presentation, interaction, navigation
or user-facing state contract. Restoring an established interaction identifies
that interaction and why no new experience decision is needed. Material impact
on a path without UX planning stops before edits and saves validated proposals
for `ui-small` or `feature`. Unresolved impact cannot become an exemption.
Proposals require an explicit workflow choice; nothing launches automatically.

## Planning and records

Assignments supply protocol v1 even when the task has saved older general role
prompts. They return readable Markdown plus exactly one fenced `ux_record` JSON
object. Existing final markers follow the fence. Records contain `version: 1`
and a `kind`: `applicability`, `plan`, `architecture_mapping`,
`implementation_mapping`, `consultation`, or `review_mapping`.

A plan contains `applicability` (`impact`, `rationale`, `assessed_scope`, and a
`source` array of checkout-relative `file:line` references), `criteria` (unique
`id`, observable `statement`, boolean `applicable`, and `reason` when excluded),
and `dimensions`. Each dimension has a concrete `decision` and `criterion_ids`,
or boolean `not_applicable: true` with a specific `reason`.

The dimensions are `users_tasks`, `existing_interface`, `proposal`, `components`,
`actions`, `disclosure`, `orientation`, `scrolling_navigation`, `states_recovery`,
`accessibility`, and `evidence_limits`. Describe an ordered layout or interaction,
component purposes, primary/secondary/destructive actions and availability,
essential visible status and blockers, disclosure boundaries, current workflow
position and next transition, historical boundaries and access to actions with
long content or narrow viewports. Justify hiding essential information. Cover
applicable recovery states, semantics, keyboard access, labels and focus. A short
local brief can exclude unaffected dimensions with reasons; no mockup is required.

Mapping records include the engine-supplied `plan_id` (null for exemptions) and
exactly one row per criterion in `criteria`. Architecture dispositions are
`retained`, `refined`, or `departed`, with `rationale`; changes also require a
resolved `decision` and refined observable `statement`. Implementation rows use
`implemented`, `not_applicable`, `deviation`, or `blocked`. Review rows use
`satisfied`, `not_applicable`, `deviation`, or `changes_required`. Implementation
and review rows require file/line `evidence`, `rationale`, and `uncertainty` that
distinguishes source assessment, executed checks and pending browser observations.

Structural validation rejects missing records, malformed or duplicate JSON,
duplicate/unknown criterion IDs, missing dimensions, empty values and known
placeholders. The reviewer still judges the adequacy of the reasoning. A
completion marker or successful provider turn alone cannot establish completeness.

Replacement plans include `reconciliation` rows for every preceding criterion:
`id`, `disposition` (`retained`, `refined`, `replaced`, `removed`) and `rationale`. Replacements
also name `replacement_id`; the new criterion names its `predecessor`. Retained
criteria preserve their effective statement and applicability, including approved
refinements. Refinements preserve IDs and explain their changes. Feature changes return through developer approval. Changed requirements
on `ui-small` require scope recovery. Exemption cannot discard a preceding plan.

## Approval and consultation

Developer drafts remain editable even when incomplete. Feature approval requires
a complete current mapping; errors identify the missing criterion IDs. Approval
binds the UX artifact and draft revision. Approved refinements preserve criterion
IDs and record their prior statements and reasons. To explicitly supersede advice,
the developer-approved architecture record may include `superseded_consultations`
with `id` and `rationale` for each superseded consultation. Saved advice is retained.
Material plan changes return through developer approval; specialists never approve
source.

Source routing and UX validation consume the same parsed reviewer decision.
Accepted case or whitespace variations cannot bypass blocking criteria or required
advice dispositions.

Consultation requests name a material question and affected criterion IDs. Advice
must answer that exact question at the requested source commit, include concrete
recommendations and mark each recommendation's `required` flag. A successful
same-commit consultation is consumed rather than repeatedly requested. Failed
attempts can be explicitly retried. Review mappings include `consultations` rows
with `consultation_id`, `recommendation_id`, `disposition` and `rationale`.
Dispositions are `adopted`, `partly_adopted`, `deferred`, or `rejected`. Required
corrections cannot be deferred or rejected while approving source, unless explicitly
superseded through developer approval. Routine corrections go to implementation.

One selected final UX report remains advisory. Summaries distinguish not selected,
selected and reported, and selected but unavailable. Unavailable reporting remains
outstanding follow-up work and does not acquire approval authority.

## Persistence and recovery

`ux_contract` lives in existing checkpoint JSON. Engine-assigned artifact IDs carry
(task, run, execution), source snapshot, plan revision and superseded attempt IDs.
Raw responses remain in existing output keys and step history. The checkpoint
contains active applicability, plan, criteria, mappings, consultation advice and
dispositions. There is no schema migration or new HTTP endpoint.

Attempts move from assessing/planning to complete, exempt, incomplete or blocked.
Incomplete attempts name missing requirements and a permitted recovery action.
Task/run ownership, active execution, source snapshots and archive/cancellation
fences protect promotion. Checkpoint output and the next boundary save together.
Persistence compares the context's own revision and operation generation and checks
execution ancestry inside one write transaction. Reloading a newer record cannot
give an older context permission to overwrite it. Advice and mappings enter active
evidence only after all validation, including the final source snapshot, succeeds.
Invalid source review clears prior approval. A failed review or consultation inside
final validation resumes at its owning gate before QA can continue.
Submission variables cannot import UX outcomes or choose recovery destinations.
Restart uses fresh identities. Archived tasks cannot accept new evidence; existing
archive capture already includes workflow runs and step executions.

Missing planning cannot trigger generic source repair or repeated automatic
specialist retries. Explicit Continue after a missing implementation mapping
reconstructs that mapping through a read-only reviewer assignment against retained
commits, then returns to source review. It does not repeat implementation. New
material questions invalidate the prior applicability decision and require planning
or consultation before further affected edits.

Known unfinished policy-zero runs pass through compatibility handling. Workspaces,
commits, budgets, implementer conversations, raw plans and drafts are retained.
Existing edits receive an honest legacy reassessment, never fabricated pre-edit
UX involvement. Feature reassessment returns through planning and developer
approval, then source review for retained implementations. Unsupported policy
versions and unreliable boundaries stop with a specific reason. Completed history
is not rewritten. Saved roles must support read-only assessment/consultation;
incompatible saved sandboxes stop without changing their configuration.
Backend architects and bug investigators must also be read-only before applicability
assessment. That assessment receives their current directions and the approved
scope; changed directions invalidate the exemption before affected source edits.
Feedback planners must be read-only before their pre-edit handoff as well.

Active CI monitoring and publication verification save through the owning workflow
context. Explicit recovery carries the exact accepted revision into execution.
Startup recovery first reserves the stopped run and owning task against their
captured revisions; it schedules assessment or retained-commit review rather than
replaying an interrupted mutation. A failed PR repair applicability assessment
returns through the repair parent for one explicit read-only retry before edits.

## Acceptance mapping and QA handoff

| Criteria | Implementation |
| --- | --- |
| UX-1 | Applicability routing and guards before implementation, revisions and repairs |
| UX-2 through UX-7 | Required planning dimensions, concrete criteria, role and assignment instructions |
| UX-8 | Record validators, preserved raw attempts and structured protocol failures |
| UX-9 | Plan-scoped IDs, architecture/implementation/review mappings and approval lineage |
| UX-10 | Source-bound consultation and explicit recommendation disposition |
| UX-11 | Reviewer source authority, revision-bound developer approval, scope routing and unchanged validation/publication restrictions |
| UX-12 | Evidence limits and three distinct advisory report outcomes |
| T-1 through T-3 | Durable attempts, execution fences and explicit legacy reassessment |
| T-4 | Repository-only changes, no dependencies or migration |

Implementation uses shared assignment guards for dynamically built validation and
recovery assignments instead of copying the protocol into each template. Missing
implementation reporting has a dedicated read-only recovery assignment; this
preserves committed work without repeating edits. These are implementation details
of the approved recovery rules, not additional source approval owners.

Source review and QA execution are separate gates. Focused regression sources
cover parsing, routing, approval coverage, consultation disposition, saved prompts,
recovery, legacy checkpoints and stale/cancelled/archive ownership. Tests, lint,
typecheck and builds were not run during implementation. Browser, responsive,
keyboard and observed usability acceptance remain pending separate authorization.
