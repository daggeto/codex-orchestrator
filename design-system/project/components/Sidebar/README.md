# Sidebar

The sidebar holds global navigation, workspaces and recent tasks at `sidebar-width` (248px) on `surface`.

Top to bottom: product name, Overview, Needs you (with a `status-waiting` count when non-zero), then `overline` groups for workspaces and recent tasks. Items are 32px, `body-sm`, `fg-muted`; the active item is `interactive-soft` with `fg` text. Counts are tabular in a `surface-raised` pill.

**The consumer provides** the workspaces, the task list and the active route. Below 1000px the sidebar moves into a sheet behind a menu button. Replaces `RepositorySidebar` styling.
