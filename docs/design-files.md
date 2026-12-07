# Design files

`feature` and `feature-lite` can follow a Pencil (`.pen`) design instead of having
the UX agent design the experience. Pick the file when you start the task, and the
UX agent turns it into a spec the architect plans from.

## Choosing a file

In the task composer, select `feature` or `feature-lite` and use **Design file**:

- **None** keeps the normal flow: the UX agent designs the experience.
- The list shows `.pen` files in the selected checkout, tracked or untracked (ignored
  files are skipped). Committing designs next to the code keeps them reviewable.
- **Other .pen file…** accepts any absolute path, such as a file on your Desktop.

From the command line, pass the absolute path as a workflow input:

```sh
make task ARGS='"Build the home dashboard" --workflow feature -v design_file=/Users/me/Designs/home.pen'
```

The task stores the resolved absolute path. Submission fails if the file is missing,
is not a `.pen` file, or the workflow does not read design files.

## What the agents do with it

1. **UX brief.** The UX agent reads the file through the Pencil MCP server, finds the
   frames that match the request and writes `design_spec`: frames, layout, components,
   tokens with values, exact copy and the existing codebase component each element
   maps to. It lists the states the design leaves out (loading, empty, error,
   keyboard, focus) and fills them with existing patterns, marked as its decisions.
   It flags conflicts instead of silently changing the design.
2. **Plan and implementation.** The architect and implementer get `design_spec` as
   text, so they never open the `.pen` file themselves.
3. **UX review.** In `feature`, the advisory UX review also rates fidelity to the
   named frames and lists visual differences to confirm in the browser.

## Access and permissions

Pencil access is granted per task, not stored in agent profiles. When a task starts
with a design file, each role whose node reads `{{design_file}}` (in the built-in
graphs, `feature-ux-designer` and `senior-ux-designer`) gets for that task only:

- the design-mode rules appended to its system prompt;
- a dedicated `orch-pencil` MCP server with the save tool disabled;
- Claude: `dontAsk` instead of plan mode, with these pre-approved: the three Pencil
  tools, source reading (`Read`, `Grep`, `Glob`, `LS`) and read-only git commands
  (`git diff`, `log`, `show`, `status`, `ls-files`). Anything else, such as edits
  and other shell commands, is denied;
- Codex: the same server limited to those three tools, approved without prompting.

Tasks without a design file, and other workflows using the same roles, run exactly
as before. Edited agent profiles keep their edits.

## Requirements

- The Pen app must be running. The file does not need to be open.
- Pen must be installed in `/Applications`; otherwise a task with a design file is
  rejected at submission.
- The prompt limits `execute` to reading calls; the tool itself can also edit, so
  this rule relies on the prompt.
- If Pencil is unavailable during the run, the UX node returns blocked and asks you
  to start Pen.

Graphs stored before this change are upgraded once at startup: their `ux`, `plan`,
`implement` and `ux-review` nodes get the new prompts, and the earlier definition
stays in the workflow revision history. Custom graphs can opt in by referencing
`{{design_file}}` in a node's instructions.
