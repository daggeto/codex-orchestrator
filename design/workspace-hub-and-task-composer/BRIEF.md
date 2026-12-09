# Design brief: Workspace hub and task composer

| | |
|---|---|
| Project | codex-orchestrator |
| Checkout | `/Users/arturingelevic/Projects/codex-orchestrator` |
| Branch | main |
| Design | Workspace hub and task composer (`workspace-hub-and-task-composer`) |
| Design system | `/Users/arturingelevic/Projects/codex-orchestrator/design-system/` |
| Date | 2026-12-09 |
| Save to | `/Users/arturingelevic/Projects/codex-orchestrator/design/workspace-hub-and-task-composer/` |

## How to work

1. Read the whole brief. Ask me about anything that blocks a good design before you start.
2. Read and follow the project's design system in `/Users/arturingelevic/Projects/codex-orchestrator/design-system/` (its README, tokens.json and component guidelines) before you design. Where this brief and the design system disagree, ask me.
3. Design every screen and state listed below on a Design canvas. Follow the visual direction and the existing design system named in the brief, and avoid everything in the Avoid section.
4. When I approve the canvas, export it to the folder above exactly as described in "Deliverable". Coding agents read that folder as direction and rebuild it with the project's own components, so clarity of hierarchy, content, copy and states matters more than pixel polish.

## Deliverable

Write this folder structure:

```text
/Users/arturingelevic/Projects/codex-orchestrator/design/workspace-hub-and-task-composer/
  design.json       manifest (required)
  BRIEF.md          this brief, verbatim
  tokens.json       design intent: color, type, spacing and radius roles with values
  screens/          one .html file per screen and state
  assets/           images and icons the screens use (optional)
```

Rules:
- One self-contained static HTML file per screen and state, named `<screen-id>-<state>.html` (for example `workspace-hub-and-task-composer-empty.html`). Inline the CSS. No JavaScript frameworks, no CDN links, no remote fonts or images: put any asset in `assets/` and link it relatively.
- Use real content and copy from the brief, never lorem ipsum. Use semantic HTML: real buttons, links, labels and headings.
- Each screen file shows exactly one state at its intended viewport width.
- `tokens.json` names roles, not just values, for example `{"color": {"surface": "#…", "text": "#…", "accent": "#…"}, "type": {"body": "…", "heading": "…"}, "space": [4, 8, 12, 16, 24, 32], "radius": {"control": 6}}`. Reuse the project's existing token names where the brief names them.
- `design.json` lists every screen file:

```json
{
  "version": 1,
  "name": "Workspace hub and task composer",
  "slug": "workspace-hub-and-task-composer",
  "created": "<ISO 8601 timestamp>",
  "brief": "BRIEF.md",
  "tokens": "tokens.json",
  "screens": [
    {
      "id": "<screen-id>-<state>",
      "title": "<Screen>, <state>",
      "file": "screens/<screen-id>-<state>.html",
      "route": "<app route or null>",
      "state": "default | empty | loading | sparse | dense | error | success | permission",
      "viewport": 1440
    }
  ]
}
```

## Problem
The workspace page (`/workspaces/:id`, used for `main` and for worktrees) puts several jobs on one page with no hierarchy. A wall-of-selects composer comes first. Then a PR list. Then one "Workspace details" card that mixes the branch, the test instance, merge SHAs, raw `git status` dumps, merge results, recovery history, archive and remove. Task history is a flat list with Older/Newer buttons. Status shows as a raw `active` badge.

The composer has the same problem. Every setting is a labelled select in one toolbar: execution, workflow, its description, its team, PR, design, isolation, base branch, continue on branch, role, model, effort and recipe. Loading and error messages pile up as paragraphs under the card.

The page should be the hub for one checkout: start a task here, see what needs you and what is running, see the facts about this checkout that matter. The composer should become one prompt-first widget that can start a task from anywhere.

## Users and job
- **Who:** one developer who runs coding agents on their own repos. Desktop, many times a day, expert, low stress but often switching context. Keyboard heavy.
- **Hub job:** "What is happening in this checkout, and what do I start next?" Success means seeing in one glance whether anything waits on them, then starting a task in a few seconds.
- **Composer job:** "Describe the work and send it to the right place." Success means typing a prompt and pressing ⌘Enter with defaults that are right 80% of the time. The other 20% (workflow, checkout, PR) take one click each.
- **Worktree-only job:** once the work is done, test it on the test instance, then merge into `main`.

## Flow
1. The user arrives at the hub from the sidebar, a repository's worktree list, a task breadcrumb or ⌘K.
2. The page header shows the checkout: repo › branch, its status and the header menu. If the worktree can merge, a `Notice` under the header offers "Merge into main".
3. The composer sits under the header. Its "where" chip is preset to this checkout. The user types a prompt, optionally changes the workflow, the checkout or PR, and presses "Start task" or ⌘Enter.
4. On success, the composer clears its draft and the new task fades into the "Running" group with a "Started" flash on its badge. The user stays on the hub.
5. Tasks that wait on the user sit at the top under "Needs you". Running tasks come next, then "History". Clicking a row opens the task page.
6. The side column answers repo questions: branch and base, ahead/behind, uncommitted changes, PRs and checks, test instance, design system, other worktrees. Raw git output sits behind "Git details".
7. **From anywhere:** the sidebar "New task" button or ⌘K → "New task" opens the same composer as a dialog, preset to the last-used repo and its default checkout. On success the dialog closes and the app goes to the new task page.
8. **Failure, start:** the task can't start, for example because the branch already exists, the backend is stopped or the workflows didn't load. An error `Notice` appears inside the composer above its footer. It says what happened and how to fix it, with raw output in a `CodeBlock` below. The prompt, chips and attachments stay. Focus moves to the notice.
9. **Failure, merge:** the merge fails because `main` moved or there are conflicts. The merge `Notice` turns to danger and offers "Retry merge" plus "Show git details".
10. **Branch:** "Remove worktree" in the header menu opens a confirm dialog. It names the branch and lists what will be lost, such as uncommitted file count and unmerged commits.

## Screens

### workspace-hub (worktree variant)
- **Purpose:** the hub for one worktree.
- **Primary action:** "Merge into main" when the worktree can merge. Otherwise "Start task". Only one is ever styled `primary`. When merge is available, "Start task" uses the secondary style.
- **Content inventory:**
  - **Breadcrumb:** repo name (`codex-orchestrator`, up to ~40 chars) › branch.
  - **Title:** branch in `mono` at title size, up to ~60 chars (e.g. `codex/fix-merge-recovery-when-main-moved`). Ellipsis, full name on hover.
  - **Status badge:** mapped from `Workspace.status` to words, never the raw value: Active, Merged, Archived, plus Dirty or Merge failed when they apply.
  - **Header meta line in `fg-muted`:** "from `main` · 3 ahead, 1 behind · 4 uncommitted".
  - **Header `Menu`:** Open in editor, Copy path (`Workspace.path`), Archive worktree, then a divider, then Remove worktree in danger.
  - **Merge `Notice`:** "All tasks finished. Test it, then merge 3 commits into `main`." [Merge into main] [Open test instance].
  - **Composer:** see task-composer.
  - **Task groups, each with an overline header and count:**
    - Needs you: Waiting for me, Waiting for your approval, Needs attention.
    - Running: Working, Ready.
    - History: Finished, Failed, Cancelled.
  - **Each row is a `TaskRow`:** status icon, title (up to ~120 chars, ellipsis), workflow name in `caption`, badge, relative time.
  - **History:** a `FilterBar` (status segment and search). A "Show 20 more" control at the end replaces Older/Newer. History holds 0 to 500+ tasks.
  - **Side column:** separate sections with hairlines and `heading` titles, no nested cards:
    - Branch: base, ahead/behind.
    - Changes: count and the 3 most recent paths, then "Show all 27 files".
    - Pull requests: 0–5, each with number, title, check status badge, link.
    - Test instance: Running or Stopped badge, URL in `mono`, Start/Stop.
    - Design system: link to the folder or "Not set up".
    - Worktrees: other worktrees of this repo, 0–20 short rows (branch, status icon, task count), plus "Main checkout".
  - **"Git details" disclosure** at the bottom of the side column. It holds the merge source and destination SHAs, the `git status` output in a `CodeBlock`, the last merge result and recovery history.

```text
┌ Sidebar ┐┌───────────────────────────────────────────────────────────────────────┐
│         ││ codex-orchestrator › codex/fix-merge-recovery     [Active] [⋯]         │
│ New task││ codex/fix-merge-recovery-when-main-moved                               │
│         ││ from main · 3 ahead, 1 behind · 4 uncommitted                          │
│         │├───────────────────────────────────────────────────────────────────────┤
│         ││ (i) All tasks finished. Test it, then merge 3 commits into main.       │
│         ││                         [Open test instance] [■ Merge into main]       │
│         │├──────────────────────────────────────────────┬────────────────────────┤
│         ││ ╭ composer ─────────────────────────────────╮ │ Branch                 │
│         ││ │ Describe the task…                        │ │ main ← 3 ahead 1 behind│
│         ││ │                                           │ │ ────────────────────── │
│         ││ │ in [codex-orchestrator › this worktree ▾] │ │ Changes  4             │
│         ││ │ using [small-change ▾] · [PR off ▾]       │ │ web/src/pages/Works…   │
│         ││ │ [📎] [Options]            [Start task ⌘↵] │ │ Show all 4 files       │
│         ││ ╰───────────────────────────────────────────╯ │ ────────────────────── │
│         ││ NEEDS YOU 1                                   │ Pull requests  1       │
│         ││ ? Approve plan for merge recovery  [Waiting]  │ #212 Fix merge…[Passing│
│         ││ RUNNING 1                                     │ ────────────────────── │
│         ││ ◌ Add ahead/behind to header       [Working]  │ Test instance [Running]│
│         ││ HISTORY 14   [All|Finished|Failed] [Search ]  │ localhost:5174  [Stop] │
│         ││ ✓ Rework composer chips   [Finished] 2h ago   │ ────────────────────── │
│         ││ ! Migrate tokens          [Failed]  Dec 8     │ Design system  Open    │
│         ││ …                                             │ ────────────────────── │
│         ││ [Show 20 more]                                │ Worktrees  4           │
│         ││                                               │ ● main                 │
│         ││                                               │ ◌ codex/design-hub  2  │
│         ││                                               │ ▸ Git details          │
└─────────┘└──────────────────────────────────────────────┴────────────────────────┘
```

### workspace-hub (main variant)
- **Purpose:** the same hub for the repo's `main` checkout.
- **Primary action:** "Start task".
- **Differences from the worktree variant:**
  - No merge notice, and no archive or remove in the menu.
  - The meta line reads "`main` · 2 behind origin".
  - Worktrees moves to the top of the side column because it is the most useful fact here.
  - The "where" chip defaults to "Isolate when needed".
  - Rows in the task list show which worktree each task ran in, as a `caption`.

### task-composer
- **Purpose:** a single prompt-first widget for starting a task. It runs inline on the hub and in a dialog everywhere else, and also replaces the composer in `RepositoryPage` and `BriefStartSheet`.
- **Primary action:** "Start task" (⌘Enter).
- **Content inventory:**
  - **Prompt textarea:** `body`, 3 lines that grow to about 12 lines, then scroll. Real prompts range from one line to several paragraphs with pasted logs.
  - **Placeholder:** "Describe the task".
  - **Attachments:** a row of file chips above the footer, each with name, size and remove. Paste and drag both work.
  - **Settings line.** It reads as a sentence, and each part is a chip that opens a popover:
    - **in [repo › checkout]:** options are "Isolate when needed", "Use main", "New worktree from…" (pick a branch or open PR), or an existing worktree.
    - **using [workflow]:** the default is `small-change`. Each list item shows the name, the one-line description and the team in `fg-muted`. The last item is "Single agent". It swaps in [role], [model] and [effort] chips.
    - **[PR on/off]:** if publication is disabled, the chip shows that it's off and says why on hover and focus ("PR/MR publication is disabled for this repo").
  - **Footer:**
    - Attach button.
    - "Options" opens a popover with base branch, continue on branch, design folder and recipe. In single agent mode it also holds model and effort overflow.
    - A dot on "Options" shows when any option differs from its default.
    - "Start task" with a `Kbd` hint.
  - Presets (`TaskPreset`) fill the prompt and chips. Drafts persist per `draftKey` as today.
  - **Loading and errors live in the chip they concern:** a skeleton value while loading, and "Workflows unavailable · Retry" in danger text on failure. No stacked paragraphs.

```text
╭──────────────────────────────────────────────────────────╮
│ Describe the task                                         │
│                                                           │
│                                                           │
│ [▣ crash.log 12 KB ×]                                     │
│ in [codex-orchestrator › Isolate when needed ▾]           │
│ using [small-change ▾]  ·  [PR on ▾]                      │
├──────────────────────────────────────────────────────────┤
│ [📎]  [Options •]                     [Start task  ⌘↵]   │
╰──────────────────────────────────────────────────────────╯
```

### task-composer-dialog
- **Purpose:** the same composer, opened from the sidebar "New task" button or ⌘K "New task".
- **Primary action:** "Start task".
- **Content:**
  - Dialog title "New task".
  - The composer, with the "where" chip preset to the last-used repo.
  - A close button.
  - Esc closes the dialog. The draft is kept.
- **Layout:** `radius-xl`, `surface-overlay`, `shadow-overlay`, `scrim`. About 640px wide, centred in the top third. Full-screen sheet below 640px.

```text
          ┌ New task ─────────────────────────────── [×] ┐
          │ ╭ composer (as above) ─────────────────────╮ │
          │ ╰──────────────────────────────────────────╯ │
          └──────────────────────────────────────────────┘
```

### where-picker (popover from the "in" chip)
- **Purpose:** choose the repo and checkout in one place.
- **Content:**
  - Search field.
  - Repos list (up to ~30; unavailable projects greyed with the reason).
  - For the selected repo, three groups: Main ("Isolate when needed", "Use main"), "New worktree from" (branches, then open pull requests with number and title), and "Existing worktrees" (branch with status icon).
  - Branch names in `mono`, with an ellipsis in the middle for long names.

```text
┌ [Search repos and branches      ] ┐
│ codex-orchestrator          ✓      │
│ pen-site                           │
│ ─ Checkout ─────────────────────── │
│ ✓ Isolate when needed              │
│   Use main                         │
│ ─ New worktree from ────────────── │
│   main                             │
│   #212 Fix merge recovery          │
│ ─ Existing worktrees ───────────── │
│   ◌ codex/design-hub               │
└────────────────────────────────────┘
```

### remove-worktree-confirm
- **Purpose:** confirm a destructive action.
- **Primary action:** "Remove worktree" in danger style.
- **Content:**
  - Message: "Remove `codex/fix-merge-recovery`? 4 uncommitted files and 3 unmerged commits will be lost."
  - Buttons: "Cancel" (default focus) and "Remove worktree".

## States
| Screen | Empty | Loading | Sparse | Dense | Error | Success | Permission / offline |
|---|---|---|---|---|---|---|---|
| workspace-hub | No tasks yet: the composer gets focus and the list area shows an `EmptyState`: "No tasks in this worktree yet. Describe one above." | Skeleton header line, skeleton composer chips, 5 skeleton `TaskRow`s and skeleton side sections, shown after 300ms | 1–3 tasks: empty groups are hidden and History shows no filter bar | Needs you and Running are never collapsed. History is paged at 20 with search, and long side lists cap at 5 with "Show all" | Workspace not found or path unavailable: a danger `Notice` with "Open repository" or "Remove from list". If one side section fails, only that section shows an inline retry | Merge done: the notice turns to a done-state "Merged 3 commits into `main`", the badge changes to Merged, and the actions become "Archive worktree" and "Back to main" | Backend disconnected: an idle `Notice` "Reconnecting…", the list is frozen and "Start task" shows why it can't start |
| task-composer | Placeholder "Describe the task" with chips at their defaults | Chips show skeleton values until workflows, roles and repos load. Prompt typing is never blocked | n/a | Long prompts scroll inside the textarea and many attachments wrap to two lines | Empty prompt on submit: inline error "Describe the task before starting it" and focus goes to the prompt. A start failure shows a danger `Notice` inside the composer with a `CodeBlock`. Each chip shows its own load failure with Retry | Hub: the draft clears and the new row fades into Running. Dialog: closes and goes to the task page | The PR chip says why it's off. Single agent mode lists only available providers, and unavailable ones show a reason |
| task-composer-dialog | Same as task-composer | Same | n/a | Same | Same, inside the dialog | Closes and goes to the new task | Same |
| where-picker | No repos: "Add a repository to start tasks" with "Add repository" | Skeleton rows | One repo and no worktrees: only the Main group | Search filters repos and branches, and groups scroll | Branches failed to load: inline "Couldn't load branches · Retry" | The selection updates the chip | Unavailable repo is greyed out with the reason |
| remove-worktree-confirm | n/a | Button shows a spinner and the dialog stays open | n/a | n/a | "Couldn't remove the worktree because a task is still running. Cancel it first." | Dialog closes, goes to the main hub and shows a Notice "Removed `branch`" | n/a |

## Visual direction
- **Follow `design-system/project/` exactly.** Use these components:
  - `PageHeader`: breadcrumb, title, `Badge` and `Menu`.
  - `Notice` for merge, errors and reconnecting.
  - `TaskRow`, `FilterBar` and `EmptyState`.
  - `CodeBlock` for git output and raw errors.
  - `Menu` for chip popovers and the header menu.
  - `Field` inside Options.
  - `Button`: one primary per view.
  - `Badge` for statuses.
  - `Kbd` hints.
- **Follow the patterns in `design-system/project/patterns.md`:**
  - "Needs you" first, sorted by urgency.
  - Skeleton rows at `row-height`.
  - Live rows fade in, and only the badge flashes.
  - The "3 updates" pill: rows never reorder under the pointer.
  - J/K/Enter on the task list.
- **Color roles:**
  - The `bg` canvas.
  - The `surface` side column and composer. The composer uses `radius-xl` and a `border`.
  - `surface-raised` for chips and hover.
  - `status-*` pairs are the only color on the page. Amber appears only for "Needs you" and an approval.
  - `interactive` for focus and selected chips.
  - `primary` for the single main button.
- **Type roles:**
  - `title` for the branch name, set in `mono` because it's a branch.
  - `heading` for side sections.
  - `overline` with a count for group headers.
  - `body` in the prompt and `body-sm` in rows and chips.
  - `caption` and `fg-muted` for workflow names and meta.
  - `mono` for paths, SHAs and URLs.
  - Tabular figures for ahead/behind, counts and times.
- **Layout:**
  - The main column holds the composer and tasks. It stays within `reading-max` so the prompt line length stays readable.
  - The side column is about 320px at ≥1280px.
  - Below 1280px the side column moves under the task list, and branch, ahead/behind and changes stay in the header meta line.
  - Below 1000px the sidebar becomes a sheet, as defined by the design system.
- **New pattern needed: the chip.** The design system has no chip or picker trigger. Add one: `control-height-sm`, `surface-raised`, `radius-md`, value in `fg`, a leading word ("in", "using") in `fg-muted`, and a chevron. It opens a `Menu`. Flag it as an addition to the design system.
- **Memorable element:** the composer's settings line reads as a plain sentence: "in codex-orchestrator › Isolate when needed, using small-change, PR on". You can check where and how the task will run before sending, without a form.
- **References:**
  - Linear's new issue modal: prompt first, properties as a quiet row of pickers, ⌘Enter to create.
  - GitHub's branch and PR sidebar: ahead/behind and check status as compact facts, not cards.
  - Vercel's project overview: the activity list as the main column, project facts in a narrow side column.
- **Look to avoid:** today's wall of labelled selects, and a dashboard of equal cards where git output, the instance and PRs all look the same weight.

## Accessibility
- Each chip is a button with `aria-haspopup="listbox"` or `"menu"`. Its accessible name includes the role and the value, e.g. "Workflow: small-change", and the visible sentence words act as its label.
- Popovers and the dialog trap focus, close on Esc and return focus to the chip or trigger.
- Full keyboard use:
  - ⌘Enter starts a task, from the prompt or from any chip.
  - Arrow keys move inside chip menus.
  - J/K move through task rows.
  - ⌘K "New task" opens the dialog.
- "Start task" is never pre-disabled. Submitting with an empty prompt shows an inline error and moves focus to the prompt.
- Paste into the prompt is never blocked, and pasting images or files adds attachments.
- Focus ring: 2px `interactive` with 2px offset on chips, rows, disclosure and buttons.
- Status always uses an icon and a word, never hue alone. This includes check status on PRs and the test instance state.
- Hit targets: chips at 28px desktop, 44px touch. The textarea is 16px or larger on mobile.
- Live region (polite) announces "Task started" and changes in merge results.
- Times are relative under a day and absolute after, using the user's locale. The full timestamp shows on hover and focus.

## Avoid
- A row of labelled selects or a settings form above the prompt.
- Cards inside cards in the side column. Use sections separated by hairlines.
- Colored left borders on the merge notice or task groups.
- Hero-metric tiles for ahead/behind or task counts. These are facts, not headline metrics.
- Amber for anything that isn't waiting on the user, such as a dirty checkout. Dirty is `status-idle` text with a count.
- Raw `git status` or SHA dumps visible by default.
- Gradients, glass blur, decorative illustrations, emoji, "→" on buttons, and fade-up on sections.
- Title case or all-caps labels other than the CSS `overline`.
- Placeholder copy. Use real branch names, workflow names and task titles.

## Success criteria
- From the hub, a task starts with the default workflow and checkout by typing and pressing ⌘Enter. No other interaction is needed.
- Changing workflow, checkout or PR takes one click plus one selection each.
- In a worktree that can merge, the only `primary` button on screen is "Merge into main".
- A task waiting on the user appears above everything except the merge notice and the composer, with no scrolling at 1280×800.
- No raw git output, SHA or raw status value (`active`) is visible until "Git details" is opened.
- The same composer appears inline on the hub, in the global dialog, on `RepositoryPage` and in `BriefStartSheet`, with only the "where" preset differing.
- Workflow, role or recipe load failures show inside the chip they affect, with Retry, and the prompt stays usable.

## Out of scope
- The task page, the conversation and the approval panel.
- Redesigning `RepositoryPage` beyond embedding the composer and the worktree list.
- The workflow builder, and editing workflows from the composer.
- Changing git, merge or recovery behaviour. This brief is about presentation only.
- A new sidebar design. It only gains a "New task" button.
- Mobile-first layouts beyond the design system's sheet behaviour.

## Assumptions
- Agent mode moves into the workflow picker as "Single agent", which reveals role, model and effort chips. It is no longer a separate toggle.
- The side column holds exactly the six proposed facts: branch and ahead/behind, changes, PRs with checks, test instance, design system, and other worktrees. Recent commits and CI on `main` are left out.
- Starting from the hub keeps you on the hub. Starting from the dialog goes to the new task page.
- The dialog presets to the last-used repo with "Isolate when needed".
- History pages at 20 rows with "Show 20 more".
- Worktree status words are Active, Merged, Archived, Dirty and Merge failed, mapped from `Workspace.status` and the merge state.
- On the hub, archive and remove live only in the header menu, and remove always asks for confirmation.

## Before you export

- [ ] Every screen and state in the States table has a file and a manifest entry.
- [ ] Copy is final and real; errors say what happened and how to recover.
- [ ] Contrast is at least 4.5:1, focus is visible, targets are at least 24px (44px on touch).
- [ ] Nothing from the Avoid list slipped in.
- [ ] `design.json` is valid JSON and every `file` path exists.
