# Button

Buttons trigger one action; label them with the verb and its object ("Approve plan", "Retry step").

**Variants.** `primary` (`primary` fill, `on-primary` label) for the single action the current state asks for, at most one per view. `secondary` (`surface-raised` with a `border-strong` outline) for everything else. `ghost` for toolbar and row actions. `danger` (`status-danger-soft` fill, `status-danger` label) for destructive actions, always behind a confirmation.

**Sizes.** Default height is `control-height` (32px). Use `sm` (`control-height-sm`, 28px) in toolbars, filter bars and row actions.

**The consumer provides** the label, an optional leading Lucide icon at 14px, and `disabled`. Buttons default to `type="button"`, as in `web/src/components/ui/Button.tsx`.

Do: keep the primary action at the trailing end of a group. Don't: use `status-waiting` or `status-done` colors on buttons; status colors describe state, not actions.

Maps to the app's `Button` variants: `primary` → primary, `secondary`/`neutral` → secondary, `danger` → danger. Drop the app's `warning` and `success` button variants.
