# Notice

Notices report an outcome or an ongoing operation inline, above the content it affects.

The fill is the state's `-soft` token, the icon its strong token, and the text stays `fg` and `fg-muted` for contrast. Use `is-danger` for failures, `is-running` for long operations such as merges, `is-done` for confirmations that persist. A notice may hold one action.

**The consumer provides** the state, a bold first sentence saying what happened, a second sentence saying what to do, and an optional action. Raw error output goes in a code block below the notice. Replaces the app's `ResourceState` error style and `.merge-progress`.
