# Assistant panel MVP handoff

Source implementation only. Automated checks and browser acceptance were deliberately not run.

The shell exposes Assistant and Cmd/Ctrl+J on every route. Features register a mode through `useAssistantMode`: an origin, context, adapter, permitted page callback and optional final action. Closing keeps turns running; clear aborts a turn. Workflow and Profile builders use this panel. Investigate reads saved failed-task evidence and maintains editable Findings. A visible approval card starts a small-change task with publication disabled. Actions are limited to applying a proposal to a mounted form and submitting a fix task.

Chats use browser localStorage, with at most 20 persisted sessions and 100 messages per session. Model preferences keep the existing key. Legacy builder chats and proposals import once. Running cards recover as failed with the same task submission key and payload. Browser storage failure leaves state in memory. A reloaded chat opened away from its origin needs the origin page mounted to restore its adapter. There are no checkout tools during investigation and no mid-chat edits.

| Criterion | Implemented source outcome | Acceptance remaining |
| --- | --- | --- |
| UX-1 | AppShell toolbar trigger; provider capture listener handles Cmd/Ctrl+J without consuming plain j/k | All routes and Overview shortcuts |
| UX-2 | AssistantPanel selects dock at 1280px, or 1680px with terminal; Sheet otherwise; shell grid narrows | Breakpoints, usable widths, focus trap and return |
| UX-3 | Chat optional hidden transcript, Enter send, IME guard, nonce prefill, empty-send error | Keyboard and empty-send flow |
| UX-4 | Provider/model/effort chip; removable included-context chips; five-chip collapse | Requests exclude removed context |
| UX-5 | useBuilderMode migrates Workflow and Profile; action executor resolves live callback; older waiting cards supersede | Apply, save separately, navigation and legacy migration |
| UX-6 | InvestigateButton registers failed/paused/interrupted contexts; event-handler auto-start; prompt requires failed-step name | Real failed-step reply accuracy |
| UX-7 | Findings editor persists, locks during turns, marks unseen updates, shows relative time; blank guard | Agent update and reload |
| UX-8 | Card and Badge state machine; approval, skip, retry, adjust; origin link when callback unavailable | Keyboard approval, polite announcements, failures |
| UX-9 | Frozen fix snapshot and persisted idempotency key; synchronous card lock; TaskService reuses submissions | Double click, timeout then retry, reload and multiple tabs |
| UX-10 | Error Notice with resend and settings; thinking line; single reply status region; reduced-motion spinner | Provider missing/timeout, draft retention and announcements |
| UX-11 | Provider survives route navigation; origin link; same-key sessions resume; unregistered EmptyState | Navigation and reload |
| UX-12 | Sheet focus handling, docked focus return, arrow/Home/End tabs, labelled icon buttons and focus ring | Complete keyboard pass and tooltips |
| B1 | assistant API validates body and maps 400/404/502 | Written route/error tests unrun |
| B2 | build_context selects task/failure/step/branch, prompt/output limits and 40,000-byte context ceiling | Written context tests unrun |
| B3 | Private recovery thread IDs select projected event payloads before serialization | Written privacy regression unrun |
| B4 | Shared no-tool command in temporary directory; last valid fenced Findings parsed and stripped | Written parser/command tests unrun |
| F6 | Turn target follows originating session, including session rename while pending | Switch modes/navigation during delayed reply |
| F7 | Reload reconciliation retains frozen card payload/key and exposes safe retry | Written recovery regression unrun |
| F8 | actions.ts pins existing worktree branch, small-change, create_mr false | Written payload regression unrun |
| F9 | Legacy import; BuilderAssistant deleted; shared storage imports updated; optional Chat props preserve callers | Existing callers and migration acceptance |
| R1 | External design folder read only, never copied | No design folder changes in task checkout |

No CLI, npm or Make commands changed, so the command catalog is unchanged. Setup and design-interview chats remain on their existing surfaces. Answer mode, expanded view, history UI, attachments, automatic approval, tool activity and settings beyond model choices are deferred.

Manual acceptance:

1. Open from toolbar and Cmd/Ctrl+J on registered and unregistered pages. Check initial focus, Esc, return focus and plain Overview j/k. Resize around 1280px and 1680px with terminal open.
2. Open each builder. Send with Enter, insert a newline with Shift+Enter, and try empty send. Approve a proposal, confirm form changes without saving, then request another proposal and confirm superseding. Navigate away before approval and use the origin link. Seed an existing builder chat and confirm it imports once.
3. Investigate a failed task. Confirm task, known step and worktree branch chips. Remove context and verify later requests omit it. Confirm the reply names the recorded step or explains missing evidence. Edit Findings, navigate and reload, and confirm preservation and Updated caption.
4. Review the frozen fix prompt and branch. Approve with rapid double clicks. Simulate a lost response and retry, including after reload: the same accepted task must be linked. Confirm a 400/409 keeps Findings and explains the failed card. Adjust through the composer or skip.
5. Simulate missing CLI, timeout and reload during a turn. Confirm readable failure, resend, model changes and retained drafts. Switch sessions while a reply is delayed; it must appear only in its originating session. Repeat with a builder renamed during the turn.
6. Complete the flow with keyboard and a screen reader. Confirm one finished-reply announcement, action announcement without focus movement, tab navigation, reduced-motion behavior and touch targets.

## Revision 2: page navigation context

Acceptance feedback: opening the workflow assistant and navigating to the feedback-loop page left the old workflow context visible. Root cause: toolbar opening preferred `activeKey` regardless of origin, and route changes did not close the panel.

`AssistantProvider.tsx` now closes the panel when the pathname changes, without aborting turns or moving focus back to the departed page. A render-time origin guard hides stale context before that effect runs, including when restoring localStorage on a different route. Toolbar and Cmd/Ctrl+J reopening choose only the current page's saved active session or registration. An unregistered destination opens the existing empty state. Live reply announcements are also scoped to the visible session, so opening another page cannot announce the previous chat. Sessions, Findings, drafts and pending replies stay attached to their original keys; returning to the origin and opening the assistant resumes them.

Criterion mapping for this revision:

- UX-1: toolbar and shortcut reopen using the current pathname. Their toggle behavior is retained.
- UX-4 and UX-5: workflow/profile context and form callbacks remain bound to their own registrations; navigation to another workflow does not resume the old workflow.
- UX-6 and UX-7: Investigate auto-start remains an explicit open event; its saved chat and Findings resume on its own task page.
- UX-11: revised in response to acceptance feedback. The panel closes on page navigation instead of displaying the origin chat across pages. Saved chats survive; the destination page determines the next open. The original cross-page origin-link flow is superseded by returning to the origin page and reopening its saved chat.
- F6: delayed success and failure still target the sending session; navigation does not cancel or retarget requests.
- F7, UX-9: reload reconciliation and action idempotency are unchanged. No storage-event listener or cross-tab synchronization was added; a restored foreign-origin panel is hidden on each tab independently.
- UX-2, UX-3, UX-8, UX-10, UX-12, B1–B4, F8, F9 and R1: no source behavior changed by this revision. Manual acceptance remains pending.

Written regression cases in `navigation.test.ts` cover destination registration selection, unregistered destinations, same-origin reload/resume, returning from another active session and different task origins. No tests, typecheck, lint, builds, browser checks or dependency installs were run.

Revision acceptance: open the assistant on Workflow A, navigate to the feedback-loop workflow, then reopen. The panel must close during navigation and show only feedback-loop context after reopening. Repeat with `/feedback`: reopening must show the unregistered empty state. Return to Workflow A and confirm its transcript and unsent draft remain. Repeat while an agent request is pending, with delayed success and delayed failure; the result must appear only in Workflow A's saved chat. Reload on the destination with a saved foreign-origin active session and confirm it is not shown. Recheck Cmd/Ctrl+J and Investigate on two different tasks.
