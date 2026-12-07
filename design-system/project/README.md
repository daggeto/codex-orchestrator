Codex Orchestrator is a control room for coding agents. People start tasks, watch agents work through a workflow, and step in only when they are needed. The interface should feel like a calm instrument panel: neutral, dense, and quiet, until something needs a human. Then exactly one thing gets loud.

Three principles decide most questions:

1. **Status is the signal.** Color is reserved for task and agent state. Chrome, navigation and primary actions stay neutral.
2. **Scan first, read second.** Lists, rows and tiles must answer "what needs me?" in one glance. Details live one click away.
3. **The human is the bottleneck.** Anything waiting on the user (an approval, a question, a failed step) is surfaced at the top of the page, in the sidebar, and in the page title count.

## Content fundamentals

- Write in plain, short sentences. Address the user as "you" and the product in the first person only in status labels that speak for the user ("Waiting for me").
- Use sentence case everywhere: buttons, headings, menu items, tabs. Never title case, never all caps except `overline` captions set by CSS.
- Name states by who has to act. Use the app's existing labels exactly: "Working", "Ready", "Waiting for me", "Waiting for your approval", "Needs attention", "Failed", "Finished", "Cancelled".
- Buttons say what happens: "Approve plan", "Send reply", "Merge and archive", "Retry step". Avoid "OK", "Submit", "Yes".
- Errors say what broke and what to do next: "The merge failed because `main` moved. Rebase the branch or retry." Show raw output in a code block below the sentence, never instead of it.
- Times are relative under a day ("4 min ago"), absolute after that ("Dec 8, 14:02"). Hover shows the full timestamp.
- No emoji, no exclamation marks, no em dashes in UI copy.

## Visual foundations

**Color.** Two themes ship: `dark` (default, as in the app) and `light`. Build every surface from the elevation ladder `bg` → `surface` → `surface-raised` → `surface-overlay`. Separate regions with `border` hairlines rather than shadows. Text is `fg`, `fg-muted` for metadata and `fg-subtle` only for timestamps and counts.

- The one primary button per view uses `primary` with `on-primary`. Everything else is a secondary or ghost button.
- `interactive` is for focus, selection and progress, not decoration. Links use `interactive-fg`.
- Status colors come in pairs: `status-*` for text and icons, `status-*-soft` for badge fills. Every status also carries an icon and a word, so no state is told apart by hue alone.
- `status-waiting` (amber) is the only color that means "you need to act". Do not use amber for warnings that need no action; use `status-idle` text instead.
- Charts use `chart-1` to `chart-4` in order on `surface`. Never reuse status colors for categorical series.

**Type.** Set UI text in the `sans` family (IBM Plex Sans, self-hosted in the app as the variable font, falling back to Segoe UI and the system font) and code, IDs, branches and paths in `mono` (IBM Plex Mono). Default text is `body-sm` in dense views (rows, tables, menus) and `body` in reading views (messages, plans). Use `display` once per page, `title` for the task name, `heading` for cards. All numbers in tables, tiles and counts use tabular figures (`font-variant-numeric: tabular-nums`).

**Spacing and density.** Everything sits on the 4px scale, `space-1` to `space-8`. Rows are `row-height` (36px) on desktop and 44px on touch. Controls are `control-height` (32px) or `control-height-sm` (28px) in toolbars. Dashboards use `space-4` card padding and gaps; reading views use `space-5`.

**Layout.** A fixed `sidebar-width` sidebar holds workspaces and tasks; the main column caps at `content-max` for dashboards and `reading-max` for the task conversation. Below 1000px the sidebar becomes a sheet behind a menu button.

**Shape.** `radius-md` for controls and rows, `radius-lg` for cards and notices, `radius-xl` for dialogs and the composer, `radius-full` for badges and dots. Cards are bordered, not shadowed; use `shadow-raised` only where a card floats over content and `shadow-overlay` for menus and dialogs.

**States.** Hover moves one step up the elevation ladder (`surface` → `surface-raised`). Selected rows use `interactive-soft` with a 2px `interactive` inset bar on the leading edge. Focus is a solid 2px `interactive` ring with 2px offset, which holds 5:1 or better on every surface in both themes. Disabled controls drop to 50% opacity and keep their layout.

**Motion.** 120ms ease-out for hover and press, 180ms for menus and sheets, a 1s linear spin for the running icon. Under `prefers-reduced-motion`, spinners stop and become a static running icon.

**Avoid.** Colored left borders on cards and messages (the app uses them on `.chat-message` and `.task-phase`; replace with a status badge or icon). Gradients, glass blur on content, decorative illustrations, and emoji.

## Iconography

Icons are Lucide (`lucide-react`), outline style, 1.5px stroke, at `icon-size` (16px) in rows, buttons and nav, and 14px inside badges. Icons inherit `currentColor`, so a status icon takes its status color from its parent.

The status icon set is fixed and matches `TaskRow`:

| State | Icon | Color |
| --- | --- | --- |
| Working, Ready | `LoaderCircle` (spins while working) | `status-running` |
| Waiting for me, Waiting for your approval | `CircleQuestionMark` | `status-waiting` |
| Needs attention, Failed | `CircleAlert` | `status-danger` |
| Finished | `CircleCheck` | `status-done` |
| Cancelled, Archived | `CircleMinus` | `status-idle` |

There is no logo. The product name is set in `sans` at `heading` weight in the sidebar header.

## Components

Each component under `components/` has a guideline and a static preview drawn with `components/bundle.css`. Status-bearing components (`Badge`, `TaskRow`, `WorkflowStepper`, `StatTile`) read the same five status pairs, so a state looks identical in the sidebar, the dashboard and the task page.
