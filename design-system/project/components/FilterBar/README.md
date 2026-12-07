# FilterBar

The filter bar sits above a list and narrows it by status and text.

A segmented control for status with counts, a search field at `control-height-sm` with a `/` shortcut, and optional view controls at the trailing end. The pressed segment lifts to `surface-overlay` with `shadow-raised`. Filters are written to the URL.

**The consumer provides** the status options with counts, the search value and the change handlers. Replaces `.task-filters`.
