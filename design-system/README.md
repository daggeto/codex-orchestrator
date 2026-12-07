# Design system

The Codex Orchestrator design system: tokens, usage rules and component guidelines for the web UI in `web/`.

- `project/` is the source of truth. Start with `project/README.md`, then `project/patterns.md` for dashboard and task layouts and `project/changes.md` for how it differs from the current app.
- `project/tokens.json` holds every color (dark and light), type style, spacing step, radius, shadow and layout size.
- `project/components/<Name>/` has a guideline (`README.md`) and a static preview (`preview.html`) for each component.
- `mockups/` holds static mockups of the overview and task pages, built only from `css/`. Each page ends with notes on what it proposes. Serve the folder (for example `python3 -m http.server -d design-system`) and open `/mockups/overview.html`.
- `css/tokens.css` is generated from `tokens.json` as CSS custom properties, and `css/components.css` is a copy of the preview stylesheet. Run `make tokens` after every `tokens.json` change.

The app keeps its own copy of the token values in `web/src/styles/tokens.css`, with the old shadcn and app names as aliases. `make lint-css` fails when that copy disagrees with `tokens.json`, when `css/tokens.css` is stale, or when any other app stylesheet uses a raw color instead of a token. `project/changes.md` maps each old variable to its new token.
