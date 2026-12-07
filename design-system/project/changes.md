# What changed from the app

This system was extracted from `web/src/styles/tokens.css`, `web/src/styles.css` and the components in `web/src/components`, then revised. Use this table to migrate the app.

| App today | This system | Why |
| --- | --- | --- |
| `--background`, `--card`, `--secondary`, `--control-background`, `--popover` (5 near-identical greys) | `bg`, `surface`, `surface-raised`, `surface-overlay` | A clear four-step elevation ladder; hover is always one step up. |
| `--primary` is near white in dark, near black in light | kept as `primary`, plus a new `interactive` blue | The source had no hue for focus, selection or links, so focus rings were grey and hard to see. |
| shadcn `--accent` (neutral hover fill) | `surface-raised`; the blue is named `interactive` | Keeps shadcn's `--accent`, `bg-accent` and `text-accent-foreground` meaning hover, so the two never collide. The app keeps every shadcn variable name as an alias of a design-system token. |
| `--warning`, `--success`, `--destructive`, `--danger` with only two soft fills | five status pairs: `status-running`, `status-waiting`, `status-danger`, `status-done`, `status-idle`, each with `-soft` | Every task state gets a consistent text, icon and badge color. Running had no color before. |
| `--success` green | `status-done` teal | Separates from `status-danger` for red-green color blindness. |
| `--border` at 15% white | `border` for hairlines, `border-strong` for control outlines | Input and checkbox edges now meet 3:1. |
| Focus `outline: 3px solid var(--primary)` | 2px `interactive` ring, 2px offset | Visible on every surface in both themes. |
| Segoe UI with ad hoc sizes (11, 12, 13, 15, 18, 24 to 32px) | IBM Plex Sans and Plex Mono, 10 named styles | Consistent hierarchy and tabular numbers for dashboards. |
| Rows 40px, buttons 32px | `row-height` 36px, `control-height` 32px, `control-height-sm` 28px | Denser lists, as in modern task trackers, with 44px on touch. |
| `border-left: 3px` on `.chat-message`, `.task-phase` | Status badge or icon | Colored side borders read as decoration and repeat what the badge says. |
| No chart colors | `chart-1` to `chart-4` | For usage and throughput charts on the overview. |
| `--flow-*` and `--builder-grid` defined in `styles.css` with raw oklch values | `flow-handoff`, `flow-review`, `flow-consult`, `flow-human`, `grid-line` | The workflow builder's relation colors are tokens like every other color, so the raw color lint can cover all app CSS. |
| `#0009` modal backdrop | `scrim` | One backdrop color per theme for dialogs and sheets. |
| No overview metrics | `StatTile`, `FilterBar`, `Timeline` components | Patterns for a dashboard landing page; see Dashboard and task patterns. |

Kept exactly: the 4px spacing scale (`--space-1` to `--space-6`), the radius steps (4, 6, 8, 12px), the 248px sidebar, the 960px conversation width, the 14px base size, the Lucide icon set, and every status label in `TaskRow.tsx`.
