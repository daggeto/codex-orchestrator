# StatTile

A stat tile shows one count that links to the list behind it. New in this system, for the overview page.

The label is `caption` in `fg-muted` with the state icon in its status color, the value is `metric` with tabular figures, and the context line is `fg-subtle`. A zero value drops to `fg-subtle` but the tile stays, so the layout never jumps. Tiles sit in an auto-fit grid with `space-3` gaps.

**The consumer provides** the label, state, value, context line and the link to the filtered list. Use at most four tiles in a row, ordered by urgency. Don't add sparklines unless the trend changes a decision.
