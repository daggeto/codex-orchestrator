# Stored workflow migration

Historical record. ui-small, backend-feature, bugfix, review, research, prototype
and backend-prototype were retired in December 2026 after the usage audit
(`make workflow-audit`), so the tables below no longer match the seeded catalog.

Original planning baseline: f4c5bf03a6868f0f3d6f91d7ca390c301f7f9c80.
The selected history was rebased onto 0cb3a32, which already seeds the additional
ordinary graph feature-designed (workflow_defs.py and feature_designed.py in that
base commit). Preserve it alongside the original 13 required names: the rebased
fresh catalog has 14 defaults, each exactly once, with system[] empty. The nine
Python-to-graph migrations remain the same. This is inherited work, not an added
migration or a change to the approved editing policy.
Implementation checkout: `/Users/arturingelevic/.codex-orchestrator/worktrees/migrate-every-workflow-registered-in-src-orchest-39aea2f50fd4`.
Branch: `orch/migrate-every-workflow-registered-in-src-orchest-39aea2f50fd4`.

## Editing policy and deviations

The approved plan makes all nine former registrations stored, versioned,
deletable graphs. Description, step limit and positions are editable. Step ids,
instructions, roles, labels, connections and workflow settings are code-owned
and are retained by the server on save (approved D1). Normal agent/human graphs
keep their existing editing behavior. Creating fixed nodes/settings through the
API is rejected. Whitelisted constructors never import arbitrary classes.

D2 preserves scope-options as public (`internal=False`), despite the original UX
brief describing it as internal. Only feedback-analysis is hidden from the task
composer. D3 allows a deleted name to be recreated as an ordinary graph; restoring
the default specialized behavior is a follow-up. Neither Git resources nor labels
are renamed. `prototype` and `backend-prototype` were never registrations.

## Source parity map

The source column references baseline builtins.py, feedback.py and scope.py.
Current factories remain the behavioral authority. `builtin_graph_seeds()` calls
them after `_final_checks`, `step_types.serialize_workflow()` encodes their complete
constructor state and changed attributes, and `graph.compile_graph()` reconstructs
the same classes without a graph preamble or an extra preparation step.
FinalValidationStep review/consultation references point to rebuilt top-level
steps; parallel research embeds its children. QA's parity test compares signatures,
step order, required roles and all workflow settings in the same environment.

| Workflow | Step ids (order) | Settings | Routes / limits | Approval, QA, publication |
|---|---|---|---|---|
| feedback-analysis (feedback.py:188) | analyse | internal true, feedback_models true, group "" | max 20 | role feedback-analyst; engine skips recovery by name (engine.py:520); hidden from the composer |
| small-change (builtins.py:29,438) | ux-compatibility, ux-mapping-recovery, prepare-worktree, ux-applicability, implement, review, revision-gate, revise, verify, checkpoint, validate, done | ux_policy 1, review_policy reviewer-v1, publication none, role_overrides implementer/reviewer effort medium, init source_revision_count 0 plus _final_checks defaults, group Build | review/verify on_approve validate, on_reject revision-gate; up to 10 revisions; max 40 | strict reviewer decisions; user checkpoint; QA FinalValidationStep(reviews=[review]) retains the shared review-namespace reference; top-level verify remains the revision review route; create_mr rejected (tasks.py:166) |
| ui-small (:446) | ux-compatibility, ux-mapping-recovery, prepare-worktree, ux-assess, implement, review, revision-gate, revise, ux-consult, final-ux-gate, ux-capture, ux-report, checkpoint, validate, done | ux 1, reviewer-v1, publication none, 4 role overrides medium, mr_* disabled vars, group Build | review consultation_routes {CONSULT_UX: ux-consult}, on_reject revision-gate; final-ux-gate on_false validate; ux-report on_approve validate; max 60 | advisory UX report; QA; local only |
| backend-feature (:487) | ux-compatibility, ux-mapping-recovery, prepare-mr, plan, ux-applicability, implement, review, revise, architect-consult, validate, done, create-mr, verify-mr | ux 1, reviewer-v1, publication optional, group Build | consultation_routes {CONSULT_ARCHITECT}; review on_approve validate; max 20 | QA; optional publication |
| bugfix (:240,442) | ux-compatibility, ux-mapping-recovery, prepare-worktree, investigate, ux-applicability, fix, verify, validate | ux 1, reviewer-v1, group Build | verify on_approve validate, on_reject fix; max 20 | QA; no publication |
| review (:300) | review | review_policy reviewer-v1, group Review and ship | strict; max 20 | none |
| research (:321) | parallel-research (embeds research-arch, research-impl), synthesize | group Explore and plan | max 20 | none |
| pr-completion (:374) | prepare, review, publish, monitor, repair, ux-mapping-recovery | ux 1, reviewer-v1, publication required, group Review and ship | max 100 | required publication; CI repair loop |
| scope-options (:541-558) | propose, save-options | role_overrides planner read-only/never, group Explore and plan, internal **false** | max 20 | read-only planner |

Existing ordinary graphs seeded once each: feedback, feature, feature-lite, design-system, plus feature-designed inherited from the rebased base. `prototype` and `backend-prototype` in WORKFLOW_GROUPS were never registered, so nothing is lost.


Implementation refinement: constructor-owned instruction templates are also
stored in attrs when they are not constructor args, so the read-only inspector
and prompt preview can show them. Rebuilding writes the same existing attribute;
this does not change routing or the signature. Named missing-workflow errors also
cover scope suggestion launch and plan-approval actions, which were additional
callers found during source inspection.

## Storage, deletion and continuation

`workflow_defs.seed_defaults` uses INSERT OR IGNORE and writes v1 history in the
same transaction. This applies to the five existing graph seeds (including inherited feature-designed) and nine moved defaults.
Missing profiles do not prevent persistence: reload lists errors and omits the
invalid workflow from the runnable catalog. Existing rows are not overwritten by
seeding, including tombstones.

`adopt_builtin_graphs` uses a transactional one-time marker,
`workflow_builtin_graphs_v1`. Existing live or deleted shadow rows for reserved
names are adopted as version+1, with earlier history retained. Matching templates
are untouched. After adoption, deletion survives restart. Optimistic saves keep
the existing version guard and 409 conflict behavior. The five existing graphs
retain their definitions and their existing narrowly scoped startup migrations.

Running engines keep their compiled object. Saved runs continue by step id, not
by signature comparison. The serializer preserves step ids and the signature;
editing description, limit or positions leaves the signature unchanged. Existing
run iteration limits remain in run config. A missing definition returns a named
Unknown workflow error from submit, Continue, recovery and run presentation.
Progress always retains recorded executions and run-era revision labels, including
after deletion and name recreation. For runs predating migration, the first template
revision supplies labels instead of any formerly reserved shadow graph. Pending
steps are appended only when the saved next step exists in the live definition.
A recreated graph missing the saved id returns a named start-a-new-task error;
it cannot silently restart at a different node.

Rollback restores old Python registrations. Old code cannot interpret fixed
nodes and must not save migrated definitions; it would drop fixed configuration.
Archive and cleanup do not require definition migration.

## Implementation mapping

| Criterion | Source evidence and implemented outcome | Validation still required |
|---|---|---|
| AC1 / UX1 | core.py starts with an empty registry; workflow_defs.py seeds the original 13 names plus inherited feature-designed (14 unique defaults) and reloads only stored definitions. | Fresh API catalog via QA. |
| AC2 / UX2 | WorkflowsPage.tsx renders link cards and conditionally renders the system section. | Browser. |
| AC3 / UX5 | step_types.py whitelist, serializer and reference builder; graph.py fixed compiler retains Workflow fields and runtime feedback model selection. | SeedParityTests and full QA. |
| AC4 | graph.py omits new fields from ordinary node serialization; fixed seeds normalize through the model. | Round-trip tests and baseline comparison by QA. |
| AC5 / UX5,6 | workflow_defs.py merge_fixed and builder proposal guards permit only description, limit and positions; node set changes fail, existing version guard retained. | StoredMigrationTests and real run. |
| AC6 | WorkflowDefService.check rejects client-created settings/fixed nodes. | StoredMigrationTests. |
| AC7 / UX4 | compiler restores group, publication policy, internal and roles; server.py API and WorkflowPicker remain unchanged. | API parity and composer. |
| AC8 / UX3 refined | Internal badge/hint in WorkflowsPage; feedback-analysis internal setting preserved; scope-options remains public. | Browser and composer. |
| AC9 / UX6 | server computes fixed_settings; editor shows plain text and retains step-limit/description editing. | Browser save/reload. |
| AC10 / UX7 | fixed validation recursively checks nested required roles, including FinalValidationStep children; invalid rows stay listed. | StoredMigrationTests and browser ProblemList. |
| AC11 / UX8 | used_by warning in editor; soft deletion plus one-time adoption marker prevents reseeding. | StoredMigrationTests and browser cancel/confirm/restart. |
| AC12 / UX9 | tasks.py, submissions.py and recovery.py return named errors. | CLI/API/scope recovery QA. |
| AC13 / UX9 refined | existing create revival produces an ordinary graph, never a fixed default restoration. | StoredMigrationTests. |
| AC14 / UX10 | identical reconstructed ids/classes retain continuation_checkpoint behavior; existing iteration_limit handling untouched. | Legacy checkpoint test and real paused run. |
| AC15 / UX10 | workflow_progress.py retains recorded steps and run-era labels after deletion/recreation; named missing-definition and missing-step errors in submissions/recovery/engine. | Deleted/recreated run QA and browser. |
| AC16 / UX11 | transactional v1 revision; successful saves append history through existing revision mechanism. | StoredMigrationTests. |
| AC17 | seed insertion and revision share a transaction; ignored insert writes no revision. | Concurrent and repeated seed tests. |
| AC18 | transactional adoption marker and version+1 history preserve shadow rows once; tombstones remain after marker. | Shadow adoption test. |
| AC19 | offline load_workflow_catalog used by CLI list; catalog descriptions explain fixed editing and permanent deletion. | make help passed; CLI integration pending QA. |
| AC20 | No tests, typecheck, lint, builds, browser checks or live service operations ran in the source stage. | QA owns automated checks; developer owns browser acceptance. |

## Handoff and limits

Added regression coverage is intentionally unexecuted. QA should run repository
Python and web checks according to the command catalog. Browser acceptance is a
separate gate: UX2/3/6/7/8 visually, UX4 in the composer, UX5/10 with real runs in
isolated data and ports. No push, publication or merge was performed.

Source inspection originally found stale feature_workflow imports in historical
Python feature/approval tests. QA repair revision 4 replaces them with an explicit
test-only shared-step composition, without restoring a production registration.
The four tests that imported BUILTIN_WORKFLOWS use compiled-seed fixtures; tests
already using supported factories retain those factories.


## Review revision 1

- F1 / AC15, UX10: workflow_progress.py now treats recorded executions as the
  progress authority even when a replacement definition exists. Run-era revision
  labels survive overlapping ids; incompatible replacement pending steps are not
  presented as resumable. Added delete/recreate and compatible-pending regressions.
- F2 / AC5, AC6, UX5–6: the builder assistant receives a fixed-editing prompt and
  accepts only description, limit and existing-position patches, normalized back
  into a complete fixed definition. The editor independently rejects incompatible
  or saved proposals before creating profiles or mutating the draft. Added Python
  proposal/prompt and frontend application-policy regressions. This replaces the
  earlier documented behavior of letting an incompatible proposal fail on Save;
  it enforces the same approved editing policy earlier, with no scope expansion.
- F3 / AC3, UX5: corrected the small-change QA reference to `reviews=[review]`,
  explaining namespace deduplication separately from top-level `verify` routing.
  No workflow factory or runtime routing was changed.

Revision validation: source inspection only. Added tests are unexecuted; QA owns
tests/typecheck/lint. Browser acceptance remains pending and must include old-run
progress after delete/recreate and applying compatible/incompatible assistant
proposals (including saved cards and profiles), alongside the original UX gates.


## Review revision 2

F4 / AC5, UX5–6: fixed assistant application now merges proposed coordinates
into the current local layout, independently of the stored structural baseline.
Empty or omitted positions from a description-only response without draft context
preserve all local card coordinates; partial positions change only the supplied
axis. Application then runs the existing automatic layout, which now fills either
missing axis while retaining supplied coordinates. Fixed structure validation and
profile-creation guards remain in place. Added unexecuted coverage for fresh-seed
responses without draft context, multiple cards, unsaved local positions and
omitted/empty/partial coordinates. No approved scope or editing-policy deviations.

Validation for this revision is source inspection only. No tests, typecheck, lint,
builds or browser checks ran. QA owns automated checks; browser acceptance must
include a fresh fixed workflow, moved cards, removal of assistant draft context,
and application of a description-only proposal without collapsing the layout.


## QA repair revision 3

QA F1: presentation assertions now inspect actual textarea/button attributes and
status class tokens. The old textarea regex also matched `disabled:` styling
classes, and the task-status assertion assumed adjacent classes. Assertions still
require an editable composer, disabled submission, failed status and danger tone.

QA F2: MessageContent accepts heading base 5 and nests supporting Markdown under
its existing h4 section, capping at h6. The reported literal-type error concerns
`headingBase={5}`, not textarea rows. PendingInput now declares `onRefresh` and
uses it for review chat/answers; only final acceptance invokes `onResolved`.
Previously the discussion callback dismissed the still-pending approval. Added
heading and callback-separation regressions. These changes support preserved
durable approval and QA separation (AC3, AC5, AC14–15); workflow definitions,
publication behavior and approved UX decisions are unchanged.

QA F3: the seven pre-existing uncommitted edits are unrelated and remain outside
this repair commit. The cancellation test double omitted the engine required by
message acceptance's restart/drain guard; its fixture now supplies draining=False
without changing the lock-order or Conflict assertions. The port-restart error
cannot be attributed from the supplied report, which contains no traceback;
its real socket reservation and process-ownership checks are preserved. QA must
capture that traceback on the repaired committed snapshot before proposing a
source change. No permissions, ownership checks or test assertions are suppressed.

For uncontaminated QA, export the repaired commit with `git archive` into a fresh
temporary directory rather than switching/stashing the selected checkout. Use
that export's src as PYTHONPATH and the selected checkout's existing Python and
Node dependencies; do not install or run against another checkout's source.
Retain the command execution session and poll it for output and exit status; do
not rely on pgrep/ps or treat a 30-second tool yield as test completion. A clean
export is validation preparation, not a second Git worktree or implementation
branch. Review must approve the repaired commit before QA runs checks there.

Source-stage validation: no tests, typecheck, lint, builds or browser checks ran.
Earlier QA results remain failed/incomplete, not reclassified as passed. Browser
acceptance remains separate and should include discussion that refreshes without
closing approval, alongside the original workflow and assistant-layout gates.


## QA repair revision 4

The complete QA command output was recovered read-only from persisted task event
328677 (`item/completed`, exit 2) and saved at
`/private/tmp/workflow-migration-python-qa-c7e090f.log`. This was evidence retrieval,
not another test run. The report's 298 tests, 6 failures and 75 errors are retained
as failed results. Tracebacks import production modules from
`/Users/arturingelevic/Projects/codex-orchestrator/src`, while tests come from the
c7e090f export. The prior export therefore did not establish Python validation of
c7e090f. The saved-step assertion, for example, saw the old generic error from
that other source, not this implementation's named error. Its assertions remain
unchanged.

F1 dispositions:

- Source ownership / AC19–20: `make test-python` now invokes a dedicated runner
  that places the selected checkout/export src first, verifies and prints the
  orchestrator import origin, and propagates it to child Python processes before
  discovery. It preserves unittest discovery arguments and exit semantics. New
  regression coverage exercises source precedence and fail-closed origin checks.
  The existing uncommitted catalog/environment edits are not adopted by this fix.
- Publication / AC3, AC7, AC12: repaired unreachable publication selection beneath
  the feedback rejection branch. Feedback publication is still rejected before
  provisioning; optional/required publication identity is persisted before
  checkout creation. Corrected the publication fixture's missing workflow name
  and added rejection-order coverage. No new publication route is authorized.
- UX validation: the missing-dimension test now removes required states_recovery
  rather than optional actions, matching REQUIRED_DIMENSIONS. Concrete placeholder,
  duplicate-id and unknown-criterion assertions stay intact. Added coverage for
  omission of optional dimensions without losing required criteria.
- Stale test contracts: expected design-system counts now include planned=0;
  the handwritten fixture supplies the documented root discovery README; canonical
  checkout comparison resolves macOS /var aliases; the split design-system review
  expects build-foundation. Agent doubles supply real role fallback fields, token
  usage and readable process pipes; task doubles explicitly set draining=False.
  Port and cancellation/ownership assertions remain intact.
- The three tests importing removed feature_workflow now use a test-only
  composition of existing shared specialist and generic approval classes. This
  does not register or restore a production feature workflow. The feature graph
  stays unchanged. Selective UX capture is explicitly retained before reporting.
- Environment: 50 errors are PermissionError from actual loopback socket binds,
  including the previously unexplained port-restart case. QA needs an execution
  environment permitting its local test sockets. No bind checks, permissions or
  assertions are changed to hide that blocker.

These are bounded source/fixture repairs supporting the original parity,
publication, durable-approval and validation contracts, with no UX policy or
architecture deviation. The seven unrelated edits stay outside the repair commit,
including unrelated parts of scripts/commands.py.

This revision ran no tests, typecheck, lint, builds or browser checks. Source
inspection does not establish that the revised Python suite passes. After source
approval QA must run the full Python suite once from the newly exported commit,
retain the printed source origin and final exit status, and use permitted local
socket operations. Frontend QA previously passed 180 tests and typecheck at
c7e090f; it is separate evidence. All browser acceptance gates remain pending.


## QA repair revision 5

Recovered the complete loopback-capable retry from persisted task event 333918
read-only, saving it at
`/private/tmp/workflow-migration-python-qa-5d2c3b3-retry.log`. The run printed the
expected export import origin and ended with 367 tests, 6 failures, 46 errors.
No test command ran during this repair stage.

F1 root-cause dispositions:

- Serializer / AC1, AC3–5, AC10, AC14, AC16–18: the instruction metadata loop in
  serialize_step reused the variable holding the whitelist type id. After that
  loop every serialized type was review_template, including embedded research
  children. Renamed the metadata loop variable. This resolves the supported cause
  of 22 unknown-type errors, 12 missing-runnable-workflow errors and the missing-QA
  assertion failure. Added a focused type-id/embedded-step regression while
  retaining complete factory-signature, catalog, save and continuation coverage.
  Constructors, step order, settings and seeding ownership are unchanged.
- Fake Docker CLI: its logs handler checked all arguments for -f, which always
  includes Compose's configuration-file flag. Finite log-tail commands therefore
  slept like follow mode, causing five timeouts. The fixture now checks only
  flags following logs. Existing lifecycle, log, cleanup and timeout assertions
  are retained, and the production runner is unchanged.
- Retry fixture / AC12–15: replaced the incomplete workflow SimpleNamespace with
  a real Workflow containing its implementer assignment. This supplies design_input
  and the full workflow contract, resolving the seven supported missing-property
  errors and their downstream zero-task-count assertion. Identity, path-spelling,
  duplicate acceptance and task-count assertions are unchanged.
- Recovery / AC12, AC15: updated the two obsolete generic refusal expectations
  to the approved named missing-workflow error and the distinct no-longer-stopped
  error. Presentation and acceptance must still agree exactly for every refusal.
- UX role fixture: prompt assertions now use the shipped role's current concepts:
  keyboard access, unavailable actions, recovery states, file:line evidence,
  outstanding validation and read-only ownership. No role instructions changed.
- Preview security fixture: percent-encoded traversal segments now reach the
  intended file endpoint rather than being normalized by the HTTP client to a
  different route. The exact 404 body and no-store requirements remain intact;
  the server's traversal rejection and response contracts are unchanged.

All six reported assertion failures and all 46 errors have a source-supported
repair disposition above; this is not a claim that the suite now passes. No new
UX or technical-plan deviation was introduced. The seven unrelated working edits
remain excluded. After source approval QA owns the next full Python pass against
this commit's clean export with permitted loopback sockets, retaining the import
origin and final exit status. Frontend source is unchanged; the reported 180 web
tests and typecheck pass are prior QA evidence. Browser acceptance remains a
separate pending gate under the original criteria and prior repair handoffs.


## QA repair revision 6

F1 / AC3, AC7, AC20: RoutingTests now loads the checkout's shipped role TOMLs
through load_all_roles rather than using object() placeholders. Graph validation
reads backend for per-node effort and may read fallback settings; the complete
RoleConfig contract is now available in all three routing-test compilation sites.
The real cross-provider role choices are retained. Every existing routing,
publication, preamble and recovery assertion stays unchanged. No production code,
workflow definitions, roles or approved UX criteria changed.

The selected branch was already at 47def3cb31cd05956d4367e738170d6ee69e3856 when
this repair began, with no working edits. Existing commits were retained. No tests,
typecheck, lint, builds or browser checks ran here. Only dependency-free start/dev
help was read. The preceding QA retry remains reported evidence with one Python
error, and frontend QA remains reported evidence of 180 passing tests/typecheck.
Fresh source review and QA are required; browser acceptance remains separate.

## How to try the workflow migration locally

Requires the worktree's installed .venv and web/node_modules (already used by QA).
For a new environment, the repository setup commands are make install and
make web-install; respect any installation restrictions. The UI list/editor needs
no provider account, secrets or seeded tasks. First start seeds the workflows and
roles into a fresh disposable SQLite database. Actual runs and the assistant need
the codex/claude CLIs and their normal authenticated accounts with access to the
models in roles/*.toml; use each CLI's normal account setup. This migration adds
no required secret environment variables and needs no deployment.

Run from the selected worktree. The following commands create only disposable
configuration/data, use API port 18420 and UI port 15173, and disable the UI's
backend-control plugin so it cannot address the live service on port 8420.
ORCH_MANUAL_DIR is a temporary path generated locally; PYTHONPATH selects this
worktree's src. Neither variable contains a secret.

```sh
cd /Users/arturingelevic/.codex-orchestrator/worktrees/migrate-every-workflow-registered-in-src-orchest-39aea2f50fd4
export ORCH_MANUAL_DIR="$(mktemp -d /private/tmp/orch-workflow-manual.XXXXXX)"
cat > "$ORCH_MANUAL_DIR/config.toml" <<EOF
data_dir = "$ORCH_MANUAL_DIR/data"
roles_dir = "$PWD/roles"
project_dir = "$PWD"
api_port = 18420
base_port = 19001
browser_origins = ["http://127.0.0.1:15173"]
EOF
cat > "$ORCH_MANUAL_DIR/vite.config.ts" <<EOF
import config from '$PWD/web/vite.config.ts';
export default {
  ...config,
  root: '$PWD/web',
  plugins: config.plugins?.filter(plugin => (plugin as { name?: string })?.name !== 'local-backend-controls'),
  server: {
    host: '127.0.0.1', port: 15173, strictPort: true,
    proxy: {
      '/api/terminal/ws': { target: 'ws://127.0.0.1:18420', ws: true },
      '/api': { target: 'http://127.0.0.1:18420', changeOrigin: true },
      '/health': { target: 'http://127.0.0.1:18420', changeOrigin: true }
    }
  }
};
EOF
printf 'Manual configuration: %s\n' "$ORCH_MANUAL_DIR"
PYTHONPATH="$PWD/src" make start ORCH_ARGS="--config $ORCH_MANUAL_DIR/config.toml" ARGS="--api-port 18420 --cwd $PWD --roles-dir $PWD/roles"
```

Keep that terminal open. In a second terminal, cd to the same worktree and set
ORCH_MANUAL_DIR to the printed directory, then run:

```sh
make dev ARGS="--config $ORCH_MANUAL_DIR/vite.config.ts"
```

Open http://127.0.0.1:15173/#/workflows. Verify link cards, feedback-analysis's
Internal hint, public scope-options, and small-change's Fixed settings. Open
small-change, edit its description/limit, drag cards and save; reopen it and inspect
History. Exercise assistant application with and without draft context if an
account is available. Delete a disposable default and cancel/confirm its dependency
warning; restarting with the same config should keep it deleted. The API catalog
is GET http://127.0.0.1:18420/api/workflow-defs. Normal listing has no test tasks.

Real-run acceptance requires a disposable Git repository registered in this local
service and authenticated model accounts. Keep publication disabled. For UX10,
use a paused pre-upgrade run in developer-owned disposable data; a fresh database
cannot demonstrate historical continuation. Those real-run and browser gates have
not been executed by the source stage. Stop these local processes with Ctrl+C in
their respective terminals; keep the disposable data if checking restart behavior.


## Review revision 7

F5 / AC1, UX1, AC19: source inspection of rebased base 0cb3a32 confirms that
feature-designed was already one of five ordinary graph seeds. The previous
13-row assertions tracked the original planning baseline and were stale after
the rebase. The catalog regression now asserts the explicit 14-name multiset,
so every originally required name and feature-designed must appear exactly once,
with an empty system list and the same runnable catalog keys. The nine migrated
workflow history assertions remain unchanged. The parity map above distinguishes
the inherited addition from the original AC1 baseline.

The command description already listed feature-designed at the start of this
revision; it now explicitly describes all 14 default workflows. No registration,
seeding, workflow definition or unrelated inherited work is changed. The prior
RoleConfig fixture repair remains in place. No new UX or technical deviation was
introduced; preserving the rebased extra workflow is the explicit disposition.

No tests, typecheck, lint, builds or browser checks ran. Fresh source review and QA
must cover this rebased committed snapshot; earlier QA does not establish its
acceptance. Browser acceptance and the local-run instructions above remain
separate. No push, publication or merge was performed.


## QA repair revision 8

F1 / AC3, AC5, AC12, AC20: validation-recovery prompt coverage now obtains
scope-options from scope_options_workflow(), its supported seed factory, rather
than importing the removed BUILTIN_WORKFLOWS registry. The exact split-instruction
assertions and all validation/review/revision assertions remain unchanged.

F2 / AC7, AC20: the workflow-listing API fixture supplies a real EventBus for
change-feed startup and cleanup. Production startup requirements are unchanged;
the test still uses a real StateStore and HTTP server and checks the same metadata.
No runtime code, workflow definitions, role configuration or UX policy changed.

Environment preparation: make web-install completed successfully through npm ci
using the existing manifest and lockfile, adding 408 packages to this checkout's
ignored web/node_modules. @tanstack/react-query is installed. No dependency
manifest, lockfile, global configuration or other checkout was edited. npm warned
that esbuild/fsevents install scripts lack allowScripts approval; no approval
settings were changed, and no build/tool execution was used to claim they work.

Fresh QA must use this selected worktree and its existing .venv/bin/python, with
the catalog's source-binding runner, and the newly prepared web/node_modules.
The exact repository commands remain make test-python, make test, make typecheck
and make lint-css where applicable. QA owns those executions after source review;
loopback access is required for aiohttp tests. Previous reported results (420
Python passes plus these two errors, CSS lint pass, and frontend missing-dependency
blockage) are not relabeled as passing. This source stage ran only setup/help and
read-only inspection: no tests, typecheck, lint, builds or browser checks ran.
The manual-run instructions above and all browser acceptance gates remain pending.

## Review repair revision 9

F6 / AC7, AC20: the workflow-listing regression now includes design_stage in
its expected metadata, matching the API field inherited from rebased base
0cb3a32. The exact dictionary comparison and all existing visibility, group,
publication and role assertions remain in place. This fixture-only correction
changes no runtime behavior or approved migration deviation.

Source inspection only: no tests, typecheck, lint, builds or browser checks ran.
Fresh QA and the separate browser/real-run acceptance gates remain required.
The local-run instructions above are unchanged.
