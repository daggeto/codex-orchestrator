# TaskRow

A task row is one line that answers "what is it, where, and does it need me?"

Layout, leading to trailing: status icon in its status color, title (`body-sm`, `fg`, ellipsis), workspace (`caption`, `fg-muted`), status `Badge`, relative time (`fg-subtle`, tabular). Height is `row-height` (36px) on desktop and 44px on touch. Hover is `surface-raised`; the selected row is `interactive-soft` with a 2px `interactive` inset bar.

Group rows by urgency with `overline` headers and counts: Needs you, Failed, Running, Recent.

**The consumer provides** the task, its workspace label and the selection. The icon and label come from `taskStatus()` in `web/src/components/TaskRow.tsx`. In the compact sidebar variant, drop the badge and time and keep the icon.
