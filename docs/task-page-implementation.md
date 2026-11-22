Task-page implementation preserves UX-1 through UX-13 from the supplied ux-assessment.md and ux-criteria.json, checked against baseline 5cb9a63. The approved plan resolves the original recovery contract gap through read-time fields and deliberately limits activity to existing timestamped payload sources. No active engine plan ID was supplied; plan_id is null rather than an invented ownership identifier. This mapping does not replace or approve the saved plan.

Worktree: /Users/arturingelevic/.codex-orchestrator/worktrees/feedback-make-the-task-page-show-current-state-w-eef287fbe9fb
Branch: orch/feedback-make-the-task-page-show-current-state-w-eef287fbe9fb

No tests, typecheck, lint, builds, installations or browser checks ran, including during revision 1. Only repository/source inspection and Make help discovery ran. The live application, database, data directory, ports and other checkouts were untouched.

Implementation adjustments: missing-run continuation now names its unavailability; closed agent tasks no longer show an unavailable reply as a current attention item. New payload timestamps are optional in TypeScript to preserve existing typed fixtures and callers, and activity omits missing/invalid timestamps. Contrast styling is task-local and source-based; rendered measurement is deferred to manual acceptance rather than starting a development process. AgentConversation.tsx, ActivityGroup.tsx, WorkflowTimeline.tsx and api/tasks.py need no source edits.

The shared retry check intentionally returns clearer refusal messages and turns an unreadable checkpoint into a conflict. Workspace status/lease checks happen before mutation; conditional writes remain race guards. Startup recovery policy is unchanged. Saved accepted retry identities still reconcile before current eligibility, as required by the existing acceptance contract.

Manual acceptance for the user, after source review:

1. In this isolated checkout, run `make test ARGS='src/taskSummary.test.ts src/taskPresentation.test.tsx'`, `make test-python ARGS='-p "test_recovery_acceptance.py"'` and `make typecheck`. No check results are claimed here.
2. Using a task-local test environment with separate ports and temporary data, inspect light and dark themes at 1792x884. Verify summary, outcome/stage, obligation and actions are above the fold. A completed fixture with the two needs_input incidents must show no current input label; both incidents belong only to collapsed Earlier incidents (2).
3. Compare task detail and recoveries JSON for completed and latest-stopped-run fixtures. Verify current/retry_eligible/retry_blocked_reason, then exercise allowed and refused fresh retries and saved request reconciliation. Confirm saved statuses remain unchanged by GETs.
4. Exercise failed/interrupted/paused/missing-run/archived, pending-input, plan-review, Ready agent, stale-data and empty states. Check cause, retained progress, next action or refusal, archive guard and acceptance-unconfirmed messaging.
5. With keyboard only, activate entry points, stage buttons, disclosures, retry and earlier activity. Verify focus after explicit actions; leave disclosures and drafts open through polling and delayed responses. Confirm current incident changes do not retain old instructions.
6. Measure rendered text contrast (4.5:1) and control/focus contrast (3:1) in both themes, including conversation, badges, errors, buttons and hover/focus states. Repeat at 320 CSS pixels and 200 percent zoom; verify no page-wide horizontal scrolling.
7. Check grouped activity outcome counts, ordering, agent links, history pagination and full conversation access. Plan decisions lack timestamps; interrupted task outcomes lack completed_at; answered request envelopes and durable task-status transitions are not exposed in detail. These are explicit follow-up backend gaps, not fabricated activity.

The final advisory UX/source review remains pending. Source implementation is not browser acceptance.

Revision 1 addresses review findings F1–F8 without changing criterion IDs. The latest reviewer directions refine the earlier implementation plan: use “Review continuation” for navigation; retain baseline Continue/Restart when scope data has no failure recovery; separate neutral replies from obligations; preserve recorded incident statuses; guard checkpoint computation; follow new current stages until manual inspection starts; and restore previous attempts on AgentPage. Empty incident disclosures are hidden, singular incident copy is corrected, and pending-action retry text no longer asks for a refresh. This document is retained for the required criterion mapping and manual handoff, rather than adding another standalone report.

Source evidence and tests are updated; tests remain unrun. Manual checks must also cover paused scope data without failure recovery, working-agent replies, each recorded incident status, stage tracking before and after manual interaction, previous attempts on AgentPage, and pending versus stale retry explanations.

```ux_record
{
  "version": 1,
  "kind": "implementation_mapping",
  "plan_id": null,
  "criteria": [
    {
      "id": "UX-1",
      "disposition": "implemented",
      "rationale": "TaskContext receives the obligation, stage and guarded controls before progression and all history.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:95",
        "web/src/components/TaskContext.tsx:10"
      ],
      "uncertainty": "Source only. Desktop fold visibility at 1792x884 remains pending."
    },
    {
      "id": "UX-2",
      "disposition": "implemented",
      "rationale": "Task incident current applicability and retry availability come from one backend read-time contract; saved incident status is not rewritten by history. Historical recommendations have no new retry action. History titles preserve the stored status, including the required needs_input wording.",
      "evidence": [
        "src/orchestrator/recovery.py:77",
        "web/src/components/RecoveryHistory.tsx:81"
      ],
      "uncertainty": "Source only. Both detail routes already call history; HTTP acceptance and captured-task browser rendering remain pending."
    },
    {
      "id": "UX-3",
      "disposition": "implemented",
      "rationale": "Stage status glyphs and text distinguish all supported states; Current differs from Showing conversation. Previous attempts moved to History. The stepper follows current-step changes until pointer, keyboard or wheel interaction starts manual inspection. AgentPage explicitly retains its collapsed PreviousAttempts block.",
      "evidence": [
        "web/src/components/WorkflowProgress.tsx:6",
        "web/src/components/WorkflowProgress.tsx:41"
      ],
      "uncertainty": "Source only. All state variants and keyboard stage navigation remain pending."
    },
    {
      "id": "UX-4",
      "disposition": "implemented",
      "rationale": "Recorded cause, retained progress and next step are visible. Shared retry refusal text and existing Continue checkpoint reasons explain unavailable actions. A task without a saved stopped run receives an explicit explanation instead of a dangling continuation link. Header navigation is labelled Review continuation; actual continuation remains in the decision workspace. Paused runs with scope data but no failure recovery retain Continue/Restart.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:121",
        "web/src/taskSummary.ts:12",
        "src/orchestrator/recovery.py:44"
      ],
      "uncertainty": "Source only. Failed, interrupted, archived, missing-run and blocked-workspace flows remain pending."
    },
    {
      "id": "UX-5",
      "disposition": "implemented",
      "rationale": "Header controls preserve the original complete/cancel/archive guards, single-flight lock and acceptance-unconfirmed warning. Continue, plan review and pending-input keep their existing identity-bearing components. Retry retains saved operation reconciliation before fresh eligibility.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:77",
        "src/orchestrator/api/recovery.py:35",
        "web/src/components/RecoveryHistory.tsx:9"
      ],
      "uncertainty": "Source only; request races, reload and multiple-tab reconciliation remain pending. An already accepted request still returns 202 idempotently even when a new request would be refused."
    },
    {
      "id": "UX-6",
      "disposition": "implemented",
      "rationale": "Historical incidents, previous attempts, reports, files, execution details and original request use collapsed disclosures. AgentHistory mounts only while its disclosure is open. Ready agent tasks retain the approved default-open conversation exception.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:153",
        "web/src/components/RecoveryHistory.tsx:85"
      ],
      "uncertainty": "Source only. Large histories, disclosure state during polling and pagination remain pending."
    },
    {
      "id": "UX-7",
      "disposition": "deviation",
      "rationale": "Activity composes recorded step, recovery, message, pending-input and final-outcome timestamps, groups consecutive same-step events with outcome counts and links agent evidence. As approved, untimed plan decisions, interrupted outcomes and unavailable durable task-status transitions are omitted rather than inferred.",
      "evidence": [
        "web/src/taskSummary.ts:37",
        "web/src/pages/TaskPage.tsx:147"
      ],
      "uncertainty": "No persistent event store was added. Recovery activity is limited to the supplied incident page; answered input requests are absent from pending_input, though response messages remain replayable. Backend timestamps and task-wide event exposure are follow-up gaps."
    },
    {
      "id": "UX-8",
      "disposition": "implemented",
      "rationale": "Task refresh failures remain in the header and activity names saved content. Existing polling is retained without SSE subscriptions. Disclosure state is independent of polling; only explicit navigation, resolution or retry acceptance moves focus. Pending task actions and stale data have separate retry explanations. Working-agent replies sit in a neutral section outside Needs your attention.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:35",
        "web/src/pages/TaskPage.tsx:106"
      ],
      "uncertainty": "Source only. Reading position, focus and draft retention under delayed responses and updates remain pending."
    },
    {
      "id": "UX-9",
      "disposition": "implemented",
      "rationale": "Existing loading and missing-task messages remain; failed initial fetch offers Retry task. Saved-state errors retain content, activity has an explicit empty state, conversations retain unavailable/waiting explanations, and recovery pagination keeps its error handling. Checkpoints are computed only for stopped workflow tasks/runs; malformed saved checkpoint data becomes a shared retry refusal. Empty incident histories skip context computation.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:51",
        "web/src/components/RecoveryHistory.tsx:101"
      ],
      "uncertainty": "Source only. Network failures, empty data and history-loading errors remain pending."
    },
    {
      "id": "UX-10",
      "disposition": "implemented",
      "rationale": "Entry buttons focus target headings without submitting. Native disclosures and buttons provide keyboard semantics; explicit stage selection opens the conversation and focuses its heading. Input dismissal/resolution and accepted retry focus the status summary. Task-local focus-visible outlines are opaque.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:37",
        "web/src/styles.css:693"
      ],
      "uncertainty": "Source only. Keyboard traversal, focus indicators and asynchronous control removal require manual acceptance."
    },
    {
      "id": "UX-11",
      "disposition": "implemented",
      "rationale": "Task-local danger text uses foreground, essential control borders use muted foreground and focus outlines use opaque foreground; stepper status has text plus glyphs. Global theme tokens and conversation component behavior are unchanged.",
      "evidence": [
        "web/src/styles.css:703",
        "web/src/components/WorkflowProgress.tsx:6"
      ],
      "uncertainty": "Rendered contrast was not measured because browser acceptance is reserved for the user. AA text 4.5:1 and control/focus 3:1 remain unverified in both themes; no claim of visual acceptance."
    },
    {
      "id": "UX-12",
      "disposition": "implemented",
      "rationale": "Task actions stack and wrap on small screens; the existing vertical stepper is retained. Long button text and timestamps wrap, with task containers allowed to shrink.",
      "evidence": [
        "web/src/styles.css:675",
        "web/src/styles.css:706"
      ],
      "uncertainty": "Source only. 320 CSS pixels and 200 percent zoom require manual acceptance; no browser checks ran."
    },
    {
      "id": "UX-13",
      "disposition": "implemented",
      "rationale": "Closed tasks keep worktree testing and merge controls in a separately named section with original guards. Completion is stated independently from archived state and optional worktree actions; old incidents remain recorded history.",
      "evidence": [
        "web/src/pages/TaskPage.tsx:139",
        "web/src/taskSummary.ts:30"
      ],
      "uncertainty": "Source only. Worktree availability, merge, archive and publication outcomes are not asserted or exercised."
    }
  ]
}
```
