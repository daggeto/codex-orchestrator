# Design system

The Codex Orchestrator design system: tokens, usage rules and component guidelines for the web UI in `web/`.

- `project/` is the source of truth. Start with `project/README.md`, then `project/patterns.md` for dashboard and task layouts and `project/changes.md` for how it differs from the current app.
- `project/tokens.json` holds every color (dark and light), type style, spacing step, radius, shadow and layout size.
- `project/components/<Name>/` has a guideline (`README.md`) and a static preview (`preview.html`) for each component.
- `mockups/` holds static mockups of the overview and task pages, built only from `css/`. Each page ends with notes on what it proposes. Serve the folder (for example `python3 -m http.server -d design-system`) and open `/mockups/overview.html`.
- `css/tokens.css` is generated from `tokens.json` as CSS custom properties, and `css/components.css` is a copy of the preview stylesheet. Regenerate `tokens.css` whenever `tokens.json` changes.

The app does not import these files yet. Migrating `web/src/styles/tokens.css` is a separate change; `project/changes.md` maps each old variable to its new token.
