# Dashboard and task patterns

These patterns come from how the best operations dashboards and task trackers handle dense, fast-changing work. Apply them before inventing a new layout.

## The overview page

1. **Attention strip first.** The top of the overview is a row of `StatTile`s: Needs you (waiting), Running, Failed in the last 24h, Finished today. Each tile is a link to the task list filtered to that state. A tile with a zero count stays visible but drops to `fg-subtle`.
2. **Then the queue.** Below the tiles, a single `TaskRow` list sorted by urgency: waiting, then failed, then running, then the rest by last update. Group headers use `overline` with a count.
3. **Activity last.** Recent events as a `Timeline` in a side column on wide screens, below the list on narrow ones.

Never put charts above the queue. A chart answers "how are we doing"; the queue answers "what do I do now", which is the more frequent question.

## Lists and tables

- One line per item. Title in `fg`, secondary facts in `fg-muted`, state at the trailing edge as a `Badge` or status label. Truncate titles with an ellipsis and show the full text on hover.
- Rows are whole links. Row actions appear on hover and on focus, at the trailing edge, as `control-height-sm` ghost buttons.
- Filters live in a `FilterBar` above the list: a segmented status filter, a search field, and a view menu. The active filter is reflected in the URL so a filtered view can be shared.
- Empty results use `EmptyState` with one sentence and one action ("No failed tasks this week. Show all tasks").
- Loading uses skeleton rows at `row-height`, never a full-page spinner.

## The task page

- Header: breadcrumb (workspace, then task), `title`, a status `Badge`, and up to three actions. The primary action is the one the current state asks for ("Approve plan" when waiting, "Retry step" when failed).
- `WorkflowStepper` directly under the header. Completed steps fold into a "3 done" summary when there are more than five steps.
- When the task waits on the user, an `ApprovalPanel` is pinned above the conversation and the composer is disabled until it is answered.
- The conversation stays within `reading-max`. Code, diffs and terminal output use `code-bg` and scroll horizontally rather than wrapping.

## Keyboard

Power users live on the keyboard. Every list supports `J` and `K` to move, `Enter` to open, `Esc` to go back. `⌘K` opens a command palette that can jump to any task or run any page action. Show shortcuts in menus and tooltips with `Kbd` styling (`mono-sm` on `surface-raised`, `radius-sm`).

## Live updates

Tasks change while the user is looking. New rows fade in at 180ms; a row whose state changes flashes its badge once, never the whole row. Do not reorder a list under the pointer; show a "3 updates" pill at the top and reorder when it is clicked or when the pointer leaves the list.
