# CodeBlock

Code blocks show commands, logs, diffs and agent output in `mono` on `code-bg`.

Text is `code-fg`; added lines use `status-done`, removed lines `status-danger`, prompts and hunk headers `fg-subtle`. Blocks scroll horizontally instead of wrapping and cap at 600px tall. Inline code uses `surface-raised` with `radius-sm`.

**The consumer provides** the text and, for diffs, the line kinds. Syntax highlighting (Shiki in the app) should use a theme whose colors stay within these tokens.
