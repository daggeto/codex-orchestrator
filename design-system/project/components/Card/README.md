# Card

Cards group related content on `surface` with a `border` hairline and `radius-lg`.

Padding is `space-4` in dashboards and `space-5` in reading views. A card head holds a `heading` and at most one ghost action. Cards are not shadowed; use `shadow-raised` only when a card floats over other content.

**The consumer provides** the heading, an optional action, and the body. Don't nest cards, and don't add colored side borders to signal state; put a `Badge` in the head instead.
