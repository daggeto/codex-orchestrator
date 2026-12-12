# Design brief: Unified task composer

| | |
|---|---|
| Project | codex-orchestrator |
| Checkout | `/Users/arturingelevic/Projects/codex-orchestrator` |
| Branch | main |
| Design | Unified task composer (`task-composer-unified`) |
| Design system | `/Users/arturingelevic/Projects/codex-orchestrator/design-system/` |
| Date | 2026-12-10 |
| Save to | `/Users/arturingelevic/Projects/codex-orchestrator/design/task-composer-unified/` |

## How to work

1. Read the whole brief. Ask me about anything that blocks a good design before you start.
2. Read and follow the project's design system in `/Users/arturingelevic/Projects/codex-orchestrator/design-system/` (its README, tokens.json and component guidelines) before you design. Where this brief and the design system disagree, ask me.
3. Design every screen and state listed below on a Design canvas. Follow the visual direction and the existing design system named in the brief, and avoid everything in the Avoid section.
4. When I approve the canvas, export it to the folder above exactly as described in "Deliverable". Coding agents read that folder as direction and rebuild it with the project's own components, so clarity of hierarchy, content, copy and states matters more than pixel polish.

## Deliverable

Write this folder structure:

```text
/Users/arturingelevic/Projects/codex-orchestrator/design/task-composer-unified/
  design.json       manifest (required)
  BRIEF.md          this brief, verbatim
  tokens.json       design intent: color, type, spacing and radius roles with values
  screens/          one .html file per screen and state
  assets/           images and icons the screens use (optional)
```

Rules:
- One self-contained static HTML file per screen and state, named `<screen-id>-<state>.html` (for example `task-composer-unified-empty.html`). Inline the CSS. No JavaScript frameworks, no CDN links, no remote fonts or images: put any asset in `assets/` and link it relatively.
- Use real content and copy from the brief, never lorem ipsum. Use semantic HTML: real buttons, links, labels and headings.
- Each screen file shows exactly one state at its intended viewport width.
- `tokens.json` names roles, not just values, for example `{"color": {"surface": "#…", "text": "#…", "accent": "#…"}, "type": {"body": "…", "heading": "…"}, "space": [4, 8, 12, 16, 24, 32], "radius": {"control": 6}}`. Reuse the project's existing token names where the brief names them.
- `design.json` lists every screen file:

```json
{
  "version": 1,
  "name": "Unified task composer",
  "slug": "task-composer-unified",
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
The new task composer (`TaskComposer`, used on the workspace hub, `RepositoryPage` and `BriefStartSheet`) reads as five stacked widgets inside a `Card`:
- a textarea
- a dashed attachment drop zone that takes a full block of height even when nothing is attached
- a loose row of setting chips
- an "Options" collapsible that opens inline as a large grey panel with one badly spaced native select and pushes "Start task" down
- a footer

After a start, "Task started · Open task" appears as a stray line below the card.

It should become one prompt-first surface like a modern chat composer. The text box is the widget, settings and actions sit quietly along its bottom edge, and nothing makes it grow except the text and attachments the user adds.

## Users and job
- **Who:** one developer running coding agents on their own repos. Desktop, many times a day, expert, keyboard heavy, often switching context.
- **Job:** "Describe the work and send it to the right place."
- **Success:** type a prompt and press ⌘Enter with defaults that are right most of the time. Checking where and how the task runs takes one glance. Changing it takes one click and one selection.

## Flow
1. The user reaches the composer inline on the workspace hub, on `RepositoryPage`, in `BriefStartSheet`, or in the global "New task" dialog (sidebar button or ⌘K). Presets (`TaskPreset`) may fill the prompt, workflow, branch and PR setting. A saved draft (per `draftKey`) wins over a preset prompt.
2. Focus lands in the prompt. The user types, and may paste or drop files anywhere on the surface. Files appear as attachment chips under the text.
3. The user reads the settings sentence ("in codex-orchestrator › Isolate when needed · using small-change · PR off") and optionally changes a part. Each chip opens a `Menu`.
4. The user optionally opens Options (icon button), changes base branch, design folder, or model, effort and recipe in single agent mode, then closes it with Esc or a click outside. Changes apply immediately. A dot on the icon shows that something differs from its default.
5. The user presses "Start task" or ⌘Enter. The button reads "Starting…" and the prompt locks.
6. **Success, inline hosts:** the draft and attachments clear, a confirmation line "Task started. Open task" appears in the action row, and the new task appears in the hub's Running group. In the dialog or `afterSubmit = navigate`, the app goes to the task page.
7. **Failure, validation:** an empty prompt shows "Describe the task before starting it" under the prompt, and focus returns to it. A missing design path opens Options and focuses the path field with "Enter the absolute path of a design folder, or choose None." When workflows are unavailable, focus goes to the workflow chip, which shows "Workflows unavailable · Retry".
8. **Failure, start:** a danger `Notice` "Couldn't start the task." appears inside the surface above the action row. It shows the message, raw details in a `CodeBlock`, and "Check saved task attempt". The prompt, chips and attachments stay. Focus moves to the notice.
9. **Branch, uncertain request:** if a previous attempt's outcome is unknown, a waiting `Notice` "A saved request needs reconciliation before another task can start." with "Check saved task attempt" sits above the action row until it's resolved.

## Screens

### task-composer
- **Purpose:** the single widget for starting a task, drawn at the hub's `reading-max` (960px) and at 640px (dialog width).
- **Primary action:** "Start task" with a `Kbd` hint "⌘↵" (Ctrl ↵ off Mac). It's the only primary button in the widget. In `BriefStartSheet` it may be the secondary variant when the sheet has its own primary.
- **Content inventory, top to bottom inside one surface:**
  - **Prompt:** `body`, placeholder "Describe the task". Starts at 3 lines, grows to about 12, then scrolls inside. Real prompts run from one line ("Add ahead/behind counts to the worktree header") to several paragraphs with pasted logs.
  - **Attachment chips** (only when files exist):
    - Each shows a type icon or image thumbnail, the filename (ellipsis in the middle, ~40 chars max, e.g. `merge-failure-2026-12-10.log`), size in tabular figures ("12 KB") and a remove button.
    - Upload states: uploading (running icon), ready, failed ("Upload failed · Retry").
    - The list wraps to 2 lines, then scrolls.
    - A polite status reads "2 of 3 files ready".
  - **Row 1, the settings sentence:** quiet inline chips that read as one sentence and wrap naturally.
    - `in [codex-orchestrator › Isolate when needed ▾]`. Other values: "New worktree", "Use main", "Continue on codex/fix-merge-recovery". In a worktree it's static text: "in codex-orchestrator › this worktree".
    - `using [small-change ▾]`. Menu items show the workflow name, its one-line description and "Team: planner, coder, reviewer" in `fg-muted`. After a separator comes "Single agent".
    - In single agent mode: `role [Default Codex ▾]`.
    - `[PR off ▾]` or `[PR on ▾]` when the workflow's policy is optional. When the policy is fixed, the chip is non-interactive and explains why on hover and focus: "This workflow publishes the approved commits." or "PR/MR publication is disabled for this workflow".
  - **Row 2, the actions:**
    - Leading: attach icon button (Lucide `Paperclip`, label "Attach files") and Options icon button (Lucide `SlidersHorizontal`, label "Options", or "Options, 2 changed" with a small dot when anything differs from its default).
    - Trailing: "Start task ⌘↵". Between them, the success confirmation line when present.
  - **Inline notices** sit between row 1 and row 2 when present, one at a time:
    - start failure
    - reconciliation needed
    - "Workspace state is stale. Wait for fresh data before starting; your draft stays editable."
    - "Request storage is unavailable. Recovery works only while this page stays open."
    - "File selections are held only in memory. Keep this page open or reselect files after reloading."
- **No drop zone.** Dropping files anywhere on the surface or pasting an image into the prompt attaches it. While dragging files over the surface, its border turns `interactive` and a centred "Drop files to attach" line appears over the dimmed prompt.

```text
╭──────────────────────────────────────────────────────────────────╮
│ Fix merge recovery when main moved during a run. The retry      │
│ should rebase onto origin/main and keep the approved plan.      │
│                                                                  │
│ [▤ merge-failure-2026-12-10.log  12 KB ×] [▣ screenshot.png ×]   │
│                                                                  │
│ in codex-orchestrator › Isolate when needed ▾ · using            │
│ small-change ▾ · PR off ▾                                        │
│ [📎] [⚙•]                                    [Start task  ⌘↵]    │
╰──────────────────────────────────────────────────────────────────╯
(📎 = Lucide Paperclip, ⚙ = Lucide SlidersHorizontal; never emoji)
```

### task-composer-options
- **Purpose:** less common settings, in a popover anchored to the Options icon. It never expands the composer inline.
- **Primary action:** none. Changes apply on change. "Reset to defaults" is a quiet ghost button at the bottom. Esc or a click outside closes the popover, and focus returns to the icon.
- **Content inventory** (each `Field` appears only when it applies):
  - **Base branch** (main checkout, unless "Use main" without continue): a searchable picker.
    - Default "Current checkout (main)".
    - Group "Open pull requests": "#212 codex/fix-merge-recovery".
    - Group "Branches": names in `mono`, with "(default)" and "(origin)" suffixes in `fg-muted`. Long names use a middle ellipsis.
    - Holds 0 to 300 branches.
  - **Continue on this branch** checkbox, once a branch is chosen. The label is "Continue on this branch (push to PR #212)" when a PR exists, otherwise "Continue on this branch instead of a new one". When a PR exists, a compact line follows with the PR icon, "#212 Fix merge recovery when main moved" as a link, and its state badges.
  - **Design** (workflows with design input): options are "None, UX agent designs it", then each design folder "Task composer · 6 screens (design/task-composer-unified)", then "Other design folder…", which reveals a "Design folder path" input (placeholder "/Users/you/project/design/home-dashboard").
    - Helper when none is chosen: "No design yet? Write a design brief" (link).
    - Helper when one is chosen: "The UX agent uses this design as direction and maps it to the project's own components."
  - **Single agent mode:** Model ("Role default", then model ids such as `gpt-6.1-sol` in `mono`), Effort ("Role default", low, medium, high, xhigh), and Recipe ("None", then recipe names).
  - **Inline errors:** "Couldn't load branches." with Retry, "Couldn't load designs." with "Retry designs", and "Couldn't load recipes." with "Retry recipes".

```text
                 ┌ Options ───────────────────────────────┐
                 │ Base branch                             │
                 │ [Current checkout (main)            ▾]  │
                 │ ☐ Continue on this branch (push to PR   │
                 │   #212)                                 │
                 │   ⎇ #212 Fix merge recovery…  [Open]    │
                 │ ─────────────────────────────────────── │
                 │ Design                                  │
                 │ [None, UX agent designs it          ▾]  │
                 │ No design yet? Write a design brief     │
                 │ ─────────────────────────────────────── │
                 │                     [Reset to defaults] │
                 └─────────────────────────────────────────┘
[📎] [⚙•]  ◄ anchor
```

### task-composer-dialog
- **Purpose:** the same composer, global, opened from the sidebar "New task" button or ⌘K "New task".
- **Primary action:** "Start task".
- **Content:**
  - Title "New task" and a close button.
  - The composer, with the "in" chip preset to the last-used repo and "Isolate when needed".
  - Esc closes the dialog and keeps the draft.
- **Layout:** about 640px wide, top third of the viewport, `surface-overlay`, `radius-xl`, `shadow-overlay`, `scrim`. Below 640px it's a full-screen sheet. The composer inside has no second frame: the dialog is its surface.

```text
        ┌ New task ───────────────────────────────── [×] ┐
        │ Describe the task                               │
        │                                                 │
        │ in pen-site › Isolate when needed ▾ · using     │
        │ small-change ▾ · PR on ▾                        │
        │ [📎] [⚙]                      [Start task ⌘↵]   │
        └─────────────────────────────────────────────────┘
```

## States
| Screen | Empty | Loading | Sparse | Dense | Error | Success | Permission / offline |
|---|---|---|---|---|---|---|---|
| task-composer | Placeholder "Describe the task", chips at defaults, no attachment row, no dot on Options. Total height about 3 text lines plus two control rows | Chips show skeleton values ("Loading…" width) until workflows, roles and providers load, shown after 300ms. Typing is never blocked. Submitting: button reads "Starting…" at the same width, prompt read-only | One-line prompt, no attachments: the surface stays at its 3-line minimum | 12-line prompt scrolls inside. 10 attachments wrap to two lines then scroll. Single agent mode lengthens the sentence to two lines. Several options changed: dot plus "Options, 3 changed" | Empty-prompt inline error with focus on the prompt. Start failure `Notice` with `CodeBlock` and "Check saved task attempt". A chip whose data failed reads "Workflows unavailable · Retry" in `status-danger` with an icon. Failed upload chip with Retry | Inline host: draft clears, action row shows a `CircleCheck` "Task started. Open task" until the user types again, announced politely. Navigate hosts go to the task page | Workspace not active: prompt and chips disabled, with a `Notice` explaining why and offering "Go to main". Attachments unavailable: attach button stays visible but `aria-disabled`, with tooltip "Attachments become available after source approval and service configuration." Stale data: info `Notice`, and Start explains on submit |
| task-composer-options | All fields at defaults, "Reset to defaults" hidden | Branch picker shows skeleton rows. Design list shows a skeleton row | Only Design, or only Base branch, shown | 300 branches and 20 PRs: search plus grouped scrolling list. Single agent with all three selects plus branch | Inline "Couldn't load branches." with Retry inside the field. Invalid design path error under the input, focused | Popover closes, dot appears on the icon, the "in" chip updates (e.g. "Continue on codex/fix-merge-recovery") | Cross-repository PRs are not listed. Remote-only branches carry "(origin)" |
| task-composer-dialog | Same as task-composer, preset repo | Same | Same | Same, and the dialog grows to 70vh, then the prompt scrolls | Same, inside the dialog, focus on the notice | Dialog closes and the app opens the new task | Backend disconnected: idle `Notice` "Reconnecting…" and Start explains why it can't start |

## Visual direction
- **Design system:** follow `design-system/project/README.md` and `patterns.md`.
- **Components:**
  - `Button`: one primary, and ghost icon buttons at `control-height-sm` with tooltips.
  - `Menu` for chip choices.
  - `Field`, `Notice` and `CodeBlock` inside the composer.
  - `Kbd` for "⌘↵".
  - In code: `web/src/components/ui/Chip.tsx`, `ui/Button`, `ui/Notice` and `ui/primitives/field`. The surface replaces the `Card` wrapper in `TaskComposer.tsx`.
- **Gaps to flag as design-system additions:**
  - (a) The chip. The composer variant is ghost: no fill at rest, leading word ("in", "using") in `fg-muted`, value in `fg`, chevron, `surface-raised` on hover. That way row 1 reads as text, not as a row of pills.
  - (b) A popover that holds fields: `surface-overlay`, `shadow-overlay`, `radius-lg`, `space-4` padding.
  - (c) A searchable branch picker.
- **Color roles:**
  - Composer surface: `surface` on the hub's `bg`, with a `border` hairline and `radius-xl`.
  - Focus-within on the surface: `border-strong` hairline. The 2px `interactive` ring stays on the focused control only.
  - Chips: `fg` and `fg-muted`, `surface-raised` on hover.
  - "Start task": `primary` and `on-primary`.
  - `interactive` only for focus, the drag-over border and the Options dot.
  - `status-danger` and `status-waiting` only inside notices and failed chips.
- **Type roles:**
  - `body` in the prompt.
  - `body-sm` for chips and buttons.
  - `caption` and `fg-subtle` for attachment sizes and the file-count status.
  - `mono` for branch names, model ids and paths.
  - Tabular figures for sizes and counts.
- **Spacing:** `space-3` inner padding on the action row, `space-4` around the prompt, `space-2` between row 1 and row 2. No divider between the prompt and the rows; whitespace separates them.
- **Memorable element:** the whole composer is one calm text surface whose bottom edge reads as a plain sentence ("in codex-orchestrator › Isolate when needed · using small-change · PR off") you can click into. One neutral "Start task" is the only solid shape.
- **References:**
  - The ChatGPT/Claude composer (the developer's screenshot): one rounded surface, controls inside along the bottom, secondary controls on the left, send on the right, attach as an icon.
  - Linear's new issue modal: properties as a quiet row of pickers, ⌘Enter to create, nothing expands inline.
  - GitHub Copilot's agent task box: repo and branch pickers live inside the prompt surface.
- **Look to avoid:** the current stack of textarea, dashed drop zone, chip row, grey options panel and footer. Also the reference's blue gradient backdrop, glow and blue pill send button.

## Accessibility
- **Surface:** a labelled group "New task". The prompt has the accessible label "Task description".
- **Chips:**
  - Accessible names carry role and value ("Workflow: small-change").
  - Menus open on Enter, Space or ArrowDown and use arrow keys inside.
  - Fixed PR chips are focusable, and their reason is linked with `aria-describedby`.
- **Overlays:** the Options popover and the dialog trap focus, close on Esc and return focus to their trigger. Options reports its changed count in its accessible name, not only with the dot.
- **Keyboard:**
  - ⌘Enter / Ctrl+Enter starts the task from the prompt, any chip or inside Options.
  - Tab order: prompt, attachment chips, settings chips, attach, Options, Start.
- **Submitting:** "Start task" is never pre-disabled. Blocked starts explain themselves inline and move focus to the cause.
- **Paste and drop:** paste is never blocked. Pasted images become attachments, and drag-and-drop has a keyboard equivalent in the attach button.
- **Live regions:** a polite region announces "Task started", upload progress ("2 of 3 files ready") and chip load failures.
- **Targets and sizing:**
  - 28px controls on desktop, at least 24px hit area. 44px on touch.
  - The prompt is at least 16px on mobile.
  - Focus ring: 2px `interactive` with 2px offset.
- **Status:** failed uploads, failed chips and notices always pair an icon and a word with color.

## Avoid
- A dashed drop zone or any always-visible attachment block.
- Options expanding inline and pushing "Start task" down. A grey panel inside the card.
- Native selects with cramped spacing. Labelled selects in a row above the prompt.
- A card around the composer plus another frame inside the dialog (cards inside cards).
- The reference's gradient backdrop, glow, blue or pill send button. Sparkle and mic buttons (no such features).
- Filled pill chips that turn the sentence into a toolbar.
- Emoji icons. Use Lucide only.
- "→" on buttons, colored left borders on notices, fade-up animation, glass blur.
- Status lines floating outside the composer.
- Placeholder copy. Use the real workflow, branch and file names above.

## Success criteria
- The empty composer is no taller than 3 prompt lines plus two control rows, and its height never changes when Options opens.
- A task starts with the default workflow and checkout by typing and pressing ⌘Enter, with no other interaction.
- Changing workflow, checkout or PR takes one click plus one selection. Base branch, design, model, effort and recipe are reachable in two clicks via Options.
- Exactly one solid button is visible in the composer: "Start task".
- Every message (validation, start failure, reconciliation, stale, upload) appears inside the surface, never below it.
- The same widget renders on the hub, `RepositoryPage`, `BriefStartSheet` and the dialog. Only the preset and the success behaviour differ.

## Out of scope
- The workspace hub layout, task list and side column (covered by the workspace hub brief).
- The full where-picker redesign (repos and existing worktrees in the "in" chip). This brief keeps today's checkout choices.
- Voice input, prompt enhancement and templates.
- Workflow editing and the workflow builder.
- Backend changes to task creation, idempotency or attachment storage.

## Assumptions
- Two control rows: the settings sentence above, actions below (approved).
- Options is an icon-button popover with base branch, continue on branch, design and single-agent settings, plus a changed dot (approved).
- Base branch becomes a searchable picker instead of a native select, because repos can have hundreds of branches.
- Options gains "Reset to defaults", shown only when something changed.
- After starting on an inline host, the confirmation appears inside the action row and clears when the user types again.
- Attachment limits come from config and appear in the attach button tooltip ("Up to 10 files, 20 MiB each" as sample values).
- A workspace that isn't active shows a notice with "Go to main" rather than hiding the composer.

## Before you export

- [ ] Every screen and state in the States table has a file and a manifest entry.
- [ ] Copy is final and real; errors say what happened and how to recover.
- [ ] Contrast is at least 4.5:1, focus is visible, targets are at least 24px (44px on touch).
- [ ] Nothing from the Avoid list slipped in.
- [ ] `design.json` is valid JSON and every `file` path exists.
