# Field

Fields pair a label with an input, textarea or select, plus optional helper or error text.

The label is `caption` in `fg-muted` above the control. Controls are `control-height` with a `border-strong` outline on `surface-raised`. Placeholder text uses `fg-subtle` and never replaces the label. Errors switch the border and helper to `status-danger` and say how to fix the value.

**The consumer provides** the label, the control, and helper or error text. Keep related settings (workflow, backend, model) in a horizontal group that wraps, as the task composer does.
