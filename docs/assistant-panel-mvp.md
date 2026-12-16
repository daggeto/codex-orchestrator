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

## Revision 3: Investigate panel design fidelity

Source audit against `design/assistant-panel/BRIEF.md` (general anatomy, lines 82–110; Investigate, lines 112–148; ContextChip, line 247) and the `assistant-panel-investigate-*.html` screens. Designs were read as direction; their markup was not copied. “Fixed” below describes implemented source, with browser acceptance still pending.

| Element | Status | Reason |
| --- | --- | --- |
| Dock and responsive sheet | matches | Existing 420px dock and 1280px / 1680px terminal breakpoints are retained. |
| Header title and icon actions | fixed | One truncating title row, with Settings and Close on the right; labelled controls retain tooltips. |
| Agent chip | fixed | Focusable, single-line chip capped at 40ch; full-label tooltip and settings toggle with expanded state. |
| Context label and removable chips | fixed | Visible Context label; surface-raised, radius-full, 24px chips with truncating labels, full-value tooltips on hover/focus and compact named removers. Step and branch values use mono-sm while their prefixes remain sans. Saved labels remain compatible. |
| Five-chip limit and +N | fixed | Counts included context items; expansion focuses the first revealed remover, and removal focuses a neighbour or the selected tab/composer. |
| Chat / Findings tabs and unread state | fixed | Token-based underline, unread dot and Updated word; existing tab keyboard handling retained. |
| User and agent turns | matches | User turns use surface-raised; agent turns have no fill. Panel overrides remain scoped away from the design interview chat. |
| Action-card header, spacing and waiting state | fixed | Title left, status badge right, 12/16px padding, radius-lg and waiting border without a left accent. Existing action bodies and semantics retained. |
| Suggestions and thinking line | fixed | Rounded suggestion chips and muted thinking text with existing reduced-motion spinner handling. |
| Composer shape | matches | Existing radius-xl form retained. |
| Composer placement and Kbd hint | fixed | Composer moved outside the tabpanel scroller into the pinned bottom group; existing Kbd styling supplies “⌘J to close”. |
| Fix from findings | fixed | Existing action and button variant retained, right-aligned in the bottom group. |
| Findings textarea and Updated caption | matches | Existing editable textarea and timestamp retained; textarea is now the Findings scroll region. |
| Footer note | matches | MVP browser-storage copy retained; the screens' “Saved on Task #142” would misrepresent storage. |
| Clipping and settings expansion | fixed | Non-view sections keep their height; log or Findings scrolls. A minimum usable view and body overflow provide last-resort scrolling on short screens instead of clipping. |
| History and Expand view | deferred | Existing MVP deferrals in this document, line 33; no history UI or expanded view added. |
| Drag resizing, 360–640px | deferred | Dock remains 420px; width acceptance uses a local CSS variable override. Resizing is outside this revision's presentation repair. |
| Image attachment and Attach this page / + page | deferred | Attachments are deferred by the MVP scope, line 33. |
| Read-activity line | deferred | Tool activity is deferred by the MVP scope, line 33. |
| Settings popover and its Agent field | deferred | Current model-choice Disclosure retained; extra settings are deferred at line 33. |
| Allow changes without asking and auto-approve badge | deferred | Automatic approval is deferred at line 33. |
| Mode icon | deferred | Out of scope for the approved header revision; existing session title retained. |
| Diff preview with Show all N lines | deferred | Out of scope: retains current proposal previews and action semantics; no new preview capability. See MVP action limits and deferrals above. |
| New reply pill | deferred | Out of scope for this revision; existing log auto-scroll retained. See MVP scope above. |
| Markdown-rendered Findings | deferred | Out of scope: preserves the MVP textarea editor and stored Findings format. |
| 3 failed checks chip | deferred | Out of scope: adding it would change context-building, which this revision excludes. |
| Answer mode | deferred | Explicit MVP deferral at line 33. |

Criterion mapping (approved acceptance IDs):

| Criterion | Source outcome | Remaining uncertainty |
| --- | --- | --- |
| AC-1 | This audit covers anatomy, Investigate states and ContextChip, including deliberate deferrals. | Visual comparison pending. |
| AC-2 | `ChipRemovable` in `Chip.tsx`, agent/header markup in `AssistantPanel.tsx`, and scoped CSS enforce one line and ellipsis; full values are retained in tooltips. `types.ts` and `InvestigateButton.tsx` split mono values from prefixes. | Actual truncation and hover/focus tooltip behavior require browser acceptance. |
| AC-3 | `AssistantPanel.tsx` filters before counting, expands +N, and restores removal/expansion focus. `Chip.tsx` names each compact remover. | Keyboard and touch acceptance pending. |
| AC-4 | `AssistantPanel.tsx` pins the bottom group outside the view; `styles.css` preserves chrome size, confines normal scrolling to log/Findings and allows body scrolling at short heights. | Width, height, sheet, settings and long-content matrix pending. |
| AC-5 | Scoped CSS and existing Button/Card/Badge/Tooltip components implement tabs, unread indicator, suggestions, action heads and thinking hierarchy. | Visual fidelity pending. |
| AC-6 | Esc, sheet focus selectors, tab arrow/Home/End handler, Chat key/draftKey and enterToSend remain unchanged; provider shortcut logic is untouched. | Complete keyboard pass pending. |
| AC-7 | No browser acceptance claimed. Source evidence and manual acceptance are separated here. | Person-run acceptance below. |

Existing UX-2, UX-4, UX-8, UX-10 and UX-12 receive the presentation changes above; UX-3 retains its composer behavior. Other existing UX/backend criteria remain unchanged. No backend, provider logic, context-building, action semantics, design source or design-system files changed.

Deliberate departures: truncation caps use 80ch for context and 40ch for the agent instead of 240px, matching the brief's approximate character targets while still fitting available width. Fix from findings keeps its current button variant.

Design-system follow-up: ContextChip (ChipRemovable), assistant Tabs and Kbd were built locally from BRIEF.md:247 and tokens because design-system/project/inventory.md does not exist. Kbd reuses the existing `.kbd` class. Add these patterns to design-system/ through a design-system workflow task.

No tests, typecheck, lint, build or browser checks were run, as required by the implementation testing boundary. Browser acceptance must be performed by a person on task-local ports and temporary data, without touching the live application. Feedback capture strips the panel's `[data-feedback-widget]`, so use direct observation.

Review revision 1 resolves F1–F4 without changing the approved plan or its criterion IDs:

| Finding | Resolution and criterion | Source |
| --- | --- | --- |
| F1 | Removed the unsupported TooltipTrigger `nativeButton` prop that caused the reported type error and DOM prop leak. Controlled hover/focus tooltip behavior is retained (AC-2, AC-3). | `web/src/components/ui/Chip.tsx` |
| F2 | Suggestions keep a 28px minimum but use automatic height so wrapped text stays inside the pill (AC-5). | `web/src/styles.css` |
| F3 | Open tooltips retain the neutral chip border; the existing focus-visible ring is unchanged (AC-2, AC-5, AC-6). | `web/src/styles.css` |
| F4 | +N uses a 24px radius-full chip, with an enlarged pseudo-element hit area and exemption from the coarse-pointer height override (AC-3, AC-5). | `web/src/styles.css` |

AC-1 and AC-4 source mappings remain unchanged. AC-7 remains pending person-run browser acceptance. This revision ran no tests, typecheck, lint, build or browser checks; the reported type error was addressed from the review's source evidence. Include wrapped suggestions at 360px, neutral borders during hover/focus, and +N geometry on fine/coarse pointers in the manual pass below.

Manual browser acceptance:

1. At 1792×884, Investigate a failed task. Confirm a single-row title/actions, single-line 24px agent/context chips, raised context surfaces and rounded shape. Use a 100-character task title and branch `orch/migrate-every-workflow-registered-in-src-orchest-39aea2f50fd4`: confirm ellipsis and full tooltip on hover and remover focus, including task ID. Check agent tooltip and settings toggle; step/branch values are mono, task label sans.
2. Remove each chip by keyboard: only that chip disappears and focus moves next, previous, then selected tab/composer. With at least six context items, confirm +N, its accessible name and focus on the first newly shown remover.
3. Confirm the selected-tab underline and Findings dot plus Updated, cleared on selection. Check tab arrows, Home and End.
4. Override `--assistant-width` in devtools to 360, 420 and 640px. Test the sheet at 1279px and the terminal-open breakpoint around 1680px (1600px with terminal must use the sheet). With 40 messages, long Findings and settings open at 884px height, confirm header/chips/tabs/bottom controls remain visible, only the log or Findings scrolls, and nothing overlaps. At about 600px height, confirm body scrolling keeps all content reachable. Confirm docked behavior above the terminal breakpoint too.
5. Confirm 28px suggestion chips, muted 13px thinking line, static spinner under reduced motion, and action-card title/badge alignment, padding and waiting border without a left accent.
6. Confirm Esc closes, ⌘J toggles, focus returns to the opener, sheet initially focuses the composer, Enter sends and Shift+Enter inserts a newline. Check General and builder shared chrome; DesignBriefPage chat must remain unchanged.

## Revision 3: workspace chat

The header **Assistant (⌘J)** is the only assistant trigger. It opens workspace General chat, task chat or the current builder. Failed, paused and interrupted tasks offer **Investigate this failure** inside the panel. Worktrees offer **Set up Docker** or **Ask the agent to fix**, with a removable instance-log chip. These actions remain reachable above the composer after messages exist. An action targeting a saved conversation prefills the composer instead of sending again.

Role sessions offer **General chat** in the origin row. It uses the page checkout, or the Orch Main checkout on folderless pages, with the selected provider's default model and effort. **Back to** restores the role history. General sessions remember the pages where they were opened; legacy saved sessions still load. Unavailable checkouts leave the switch focusable with a visible reason. Pages without a role offer **Start general chat**.

`GET /api/assistant/orch-workspace` returns `{workspace}` or `{workspace: null, error}`. It reuses feedback's cached target or `FeedbackService.target_workspace()` without changing repository resolution. Docker chat uses the existing dev-setup endpoint and explicit apply cards; **Edit Docker setup** opens the Files-only editor. Old Docker histories import once.

- Endpoint `POST /api/assistant/workspace` (`src/orchestrator/workspace_assistant.py`). Body: `workspace_id`, optional `task_id` (must belong to the workspace), `messages`, `include` (`workspace`, `task`), `provider`, `model`, `effort`, optional `turn_id`.
- The CLI runs with the checkout as its working directory. Claude gets `--permission-mode acceptEdits` and file, shell and web tools, and loads the user's normal settings and `CLAUDE.md`, so the user's own deny rules still apply. Codex runs with `--sandbox workspace-write`.
- The system prompt allows edits and commands on request. It forbids switching branches, rebasing, resetting, merging, pushing or deleting unless the user explicitly asks, and it commits only when asked.
- The server refuses a turn with 409 while a runtime agent has an active turn inside the checkout, or while another chat turn runs there. Workflow role agents keep their own profiles and sandboxes.
- Each reply lists files whose git status or contents changed during the turn. Turns time out after 15 minutes. The chat is stateless on the server: the browser resends the conversation each turn.
- Turns survive a page reload. The browser saves the pending `turn_id` with the session, and the server keeps the turn running after the request disconnects and holds its result for an hour. After a reload the panel reattaches through `GET /api/assistant/workspace/turns/{turn_id}` (long-polls 25 seconds per request) and shows the reply. A turn lost to a server restart reports a 404 with a Resend option.
