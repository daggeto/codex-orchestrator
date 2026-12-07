# Timeline

The timeline lists events for a task or across the workspace, newest first.

Each event: state icon on a 1px `border` rail, a one-line summary in `body-sm`, a time in `fg-subtle` tabular figures, and an optional detail line in `fg-muted` or `mono-sm` for branches and shas.

**The consumer provides** the events with state, summary, time and detail. Collapse runs of similar events ("4 messages from builder"). Replaces `.workflow-timeline` and the monitor event list.
