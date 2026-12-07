# Badge

Badges label the state of a task, step, agent or backend with an icon, a word and a status color pair.

Use one of five states: `is-running` (`status-running`), `is-waiting` (`status-waiting`), `is-danger` (`status-danger`), `is-done` (`status-done`), `is-idle` (`status-idle`). The fill is the `-soft` token and the text and icon use the strong token. The `outline` variant is for neutral metadata such as workflow or backend names.

**The consumer provides** the state and the label text from `taskStatus()`; the icon follows the state (see Iconography). Badges are 20px tall with `radius-full`.

Do: always show the icon and the word together. Don't: make badges clickable; link the row instead.
