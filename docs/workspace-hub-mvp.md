# Workspace hub MVP implementation

Source implementation only. Automated checks and browser acceptance have not run.
Checkout: `/Users/arturingelevic/.codex-orchestrator/worktrees/refctor-worktree-main-page-and-task-0b92b2e98b31`.
Branch: `orch/refctor-worktree-main-page-and-task-0b92b2e98b31`.

## Criterion mapping

Paths below are relative to `web/src/`. Every browser outcome remains pending manual acceptance.

| Criterion | Implemented source outcome | Source | Remaining acceptance |
| --- | --- | --- | --- |
| AC-1 / UX-1 | Repository breadcrumb, mono truncated worktree title with hover title, mapped status word and tone, dirty count meta; path removed from header. | `pages/WorkspacePage.tsx`, `workspaceHub.ts`, `components/ui/PageHeader.tsx`, `styles.css` | Long names, unknown status, dirty worktree. |
| AC-2 / UX-2 | Git details starts closed; raw merge snapshots, output, conflicts, commits and recovery history live inside the disclosure. Focus ring and programmatic content focus. | `components/GitDetails.tsx`, `components/ui/Disclosure.tsx`, `styles.css` | Tab reachability and hidden content in the accessibility tree. |
| AC-3 / UX-3 | Composer uses secondary submit when an eligible or failed merge notice owns the primary action. | `pages/WorkspacePage.tsx`, `components/MergeNotice.tsx`, `components/TaskComposer.tsx` | Eligible and failed notices alongside the active composer. |
| AC-4 / UX-4 | One danger merge notice carries the failure, conflicts, retry and details action; details opens and receives focus. | `components/MergeNotice.tsx`, `pages/WorkspacePage.tsx` | Recovery-required and failed states, focus transfer. |
| AC-5 / UX-5 | Opt-in Mod+Enter, untouched small-change/auto payload, stay-on-hub success link, prompt focus and existing successful draft/file clearing. Repository-wide main history retains isolated tasks. | `components/Chat.tsx`, `components/TaskComposer.tsx`, `useWorkspaceTasks.ts`, `pages/WorkspacePage.tsx` | Actual POST, attachments, polling, task isolation and next submission identity. |
| AC-6 / UX-6 | Base UI Menu chips for checkout, workflow, role and optional PR; required/disabled publication has a focusable reason tooltip. No selects before the prompt. | `components/ui/Chip.tsx`, `components/TaskComposer.tsx` | Menu arrows, Escape and focus return; tooltip announcement. |
| AC-7 / UX-7 | Single agent reveals Role chip; model, effort and recipe in Options. Change count compares against approved hard defaults and includes presets. | `components/TaskComposer.tsx` | Switch modes, provider defaults, preset branch count. |
| AC-8 / UX-8 | Composer empty submit remains enabled when attachments are ready; inline error replaces required validation, describes the prompt and focuses it. | `components/Chat.tsx` | Empty and whitespace-only input, no native validation bubble. |
| AC-9 / UX-9 | Workflow load failure appears on its danger chip with menu Retry. Prompt stays editable. | `components/TaskComposer.tsx` | Fail workflow GET, retry, and unavailable-setting submission. |
| AC-10 / UX-10 | POST rejection retains inputs and files, focuses a danger notice with raw API details and explicit saved-attempt reconciliation. | `components/TaskComposer.tsx`, `components/Chat.tsx` | Rejected and delayed POST responses, accepted receipts from another tab, saved uncertain attempt after reload. |
| AC-11 / UX-11 | Ordered Needs you / Running / History groups with counts, times, appropriate empties, retained list during load-more and error Retry. | `workspaceHub.ts`, `useWorkspaceTasks.ts`, `pages/WorkspacePage.tsx` | Waiting, attention, ready, failure; 20/100+ pagination, failed next page. |
| AC-12 / UX-12 | Remove appears in the overflow menu only; controlled dialog focuses Cancel, reports known dirty count, retains consequence copy and single-send recovery. Removal notice stays on the page with Back to main. | `components/WorkspaceActionsMenu.tsx`, `components/RemoveWorkspace.tsx` | Menu-to-dialog focus, busy/error, accepted/uncertain receipts and reload, archive failure retry. |
| AC-13 | Existing merge button guards and the merge hook remain authoritative; uncertainty gets a waiting notice and saved-attempt action. Removal status takes notice-slot precedence. | `components/MergeNotice.tsx`, `workspaceHub.ts`, `pages/WorkspacePage.tsx` | Stale eligibility/workspace data, busy, uncertainty and recovery-required guards. |
| AC-14 | All new Chat props default to the prior required/hint/Sending behavior; keyboard submit is opt-in. | `components/Chat.tsx` | Home and TaskReply unchanged behavior, attachments and error feedback. |
| AC-15 | Navigate remains TaskComposer's default; branch, publication and checkout presets still seed the existing state and payload. | `components/TaskComposer.tsx`; unchanged `pages/RepositoryPage.tsx`, `components/BriefStartSheet.tsx` | Both callers navigate, saved draft wins, preset branch and publication are visible. |
| AC-16 | Main column uses reading-max; existing tokens style the hub/chips. At 1280px the layout gains the established 320px aside width; below it the aside follows tasks. | `styles.css`, `pages/WorkspacePage.tsx` | 1280px boundary, narrow viewport, light and dark themes. |

## Boundaries and approved shortcuts

Chip is a design-system addition implemented locally with existing tokens and Base UI Menu. No files in `design-system/` were changed. Design exports supplied direction only.

Options is inline collapsible. Main task history covers the repository, including archived tasks and tasks moved to worktrees. Only the newest window, up to 100 tasks, is polled; pages beyond it are snapshots and can become stale until reopening the hub. Worktrees are capped at five with a repository link to show all. Dirty counts are available only when the existing merge response supplies matching checkout status. No ahead/behind or commit count is invented.

The global composer dialog, Command-K, cross-repository picker, History filter, J/K navigation, skeletons and reconnecting states remain deferred. No backend, schema, API or CLI changes; no service restart, dependency installation or publication.

## Validation handoff

Read source and contracts during implementation. Updated `components/TaskComposer.test.ts` for payloads and chip handlers and added `workspaceHub.test.ts` for labels, grouping, dirty paths and merge notice precedence. These tests are written only. No tests, typecheck, lint, build or browser checks ran.

Manual acceptance:

1. Open a main hub and an active worktree hub at wide and narrow widths. Inspect long titles, mapped status, dirty meta, side sections and closed Git details. Tab through the header menu, chips and disclosure; exercise arrows/Escape and dialog Cancel focus/return.
2. Submit an empty prompt, then a prompt with attachments via Command/Ctrl+Enter. Confirm the exact empty error, unchanged defaults, stay-on-page success, cleared draft/files, prompt focus and Running row within one poll. On main confirm the task remains visible after isolation.
3. Switch workflow and optional PR, select Single agent, change Role and Options, and check the changed count. Try RepositoryPage and BriefStartSheet presets and confirm they still navigate after acceptance.
4. Exercise eligible, committing, uncertain, failed/conflicted, merged and eligibility-error merge states. Confirm one notice, the primary action, unchanged disabled guards, and Show git details opening/focusing the disclosure.
5. Simulate workflow/task-history failures and retry. Reject a task POST with API details; confirm retained prompt/chips/files, notice focus and saved-attempt reconciliation. Include delayed success/failure, a receipt from another tab and reload of an unresolved attempt.
6. Load beyond 20 and 100 tasks, including a failed older-page request; confirm retained rows, deduplication and Retry. Confirm Needs attention and waiting group ahead of Working/Ready, with final states in History.
7. On a disposable worktree only, inspect removal consequences and dirty count, cancel once, then exercise removal failure, uncertain acceptance, accepted cleanup and matching archive-failure retry. Confirm single-send protection, retained recovery on reload, no automatic navigation and Back to main.
