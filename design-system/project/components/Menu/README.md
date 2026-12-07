# Menu

Menus hold secondary actions for a page, row or backend.

`surface-overlay` with `shadow-overlay`, `radius-lg`, 4px inset padding. Items are 32px, `body-sm`, with a leading 16px icon and a trailing `Kbd` hint. The highlighted item is `surface-raised`. Destructive items are last, below a separator, in `status-danger`.

**The consumer provides** the items, their shortcuts and handlers. Replaces `.shell-menu-popup`.
