# Design files

`feature` and `feature-lite` can follow a design you prepared instead of having the
UX agent invent one. There are three steps:

1. Write a brief with the design interviewer in the orchestrator.
2. Design in Claude Desktop, which saves the result into a folder in the repo.
3. Start a task and pick that folder.

Or let the `feature-designed` workflow run Claude Design for you, as described
in [Or let a task run Claude Design](#or-let-a-task-run-claude-design).

The design is **direction, not source**. Agents take its hierarchy, content, copy
and states, then build them with the project's own components, tokens and code
patterns. They never copy the design's HTML or CSS.

## 1. Write the brief

Open a workspace and click **Design brief**, or use the "Write a design brief" link
under the composer's Design field. Describe the feature in a sentence.

The interviewer is the `design-interviewer` agent profile, which you can edit on the
Agents page. It reads the checkout first, so it doesn't ask about things the code
already answers: your stack, components, tokens, fonts and nearby screens. It then
asks one or two questions per turn about:

- audience
- the main job of each screen
- the flow
- real content
- constraints
- taste
- what's out of scope

When it has enough, the brief appears in the side column. You can rename the folder
there. **Copy brief** copies the whole thing:

- **Metadata:** project, checkout, branch, date and the absolute target folder.
- **Working instructions for Claude Desktop:** design on a Design canvas, then export
  once you approve it.
- **Folder contract:** the format described below.
- **Design sections:** problem, users and job, flow, screens with wireframes, a
  states table, visual direction, accessibility, an "Avoid" list of generic AI
  styling, success criteria, out of scope and assumptions.
- **An export checklist.**

The interview is saved in your browser for each workspace. **Start over** clears it.

You can paste, drop or attach reference images (PNG, JPEG or WebP) in the
interview, such as a screenshot of the current screen or a sketch. They use the
same upload drafts as task attachments, so `attachments_enabled` must be on. The
interviewer opens them on every turn. They are never bound to a task, so they
expire after `attachment_draft_hours`, and later turns then note the missing image.

When the repository has a design system, the interviewer reads it first and the
brief tells Claude Desktop to follow it. See [Design system](design-system.md).

## 2. Design in Claude Desktop

Paste the brief into Claude Desktop. Once you approve the design, Claude Desktop
writes it to `<checkout>/design/<slug>/`:

```text
design/<slug>/
  design.json      manifest (required; how the orchestrator finds the folder)
  BRIEF.md         the brief, verbatim
  tokens.json      design intent: color, type, spacing and radius roles
  screens/         one self-contained .html file per screen and state
  assets/          images and icons the screens use (optional)
```

`design.json` must have `"version": 1`, a `name`, and a non-empty `screens` list. In
that list, each `file` must point to a file inside the folder:

```json
{"version": 1, "name": "Home dashboard", "slug": "home-dashboard", "brief": "BRIEF.md", "tokens": "tokens.json",
 "screens": [{"id": "home-empty", "title": "Home, empty", "file": "screens/home-empty.html",
              "route": "/", "state": "empty", "viewport": 1440}]}
```

Commit the folder with the code to keep the design reviewable. The orchestrator
reads the filesystem, so an uncommitted design shows up in the composer too.

## 3. Start a task with the design

In the task composer, select `feature` or `feature-lite` and use **Design**:

- **None** keeps the normal flow, where the UX agent designs the experience.
- The list shows every folder under `design/` in the selected checkout that has a
  `design.json`, with its name and screen count. Folders with an invalid manifest
  can't be selected, and the reason is shown next to them.
- **Other design folder…** accepts any absolute path.

From the command line, pass the absolute folder path:

```sh
make task ARGS='"Build the home dashboard" --workflow feature -v design_file=/Users/me/project/design/home-dashboard'
```

Submission fails if the folder or its manifest is missing or invalid, or if the
workflow doesn't read designs.

## Or let a task run Claude Design

The `feature-designed` workflow does step 2 for you. It runs Claude Design inside the
task, then continues with the normal `feature` stages.

1. On the **Design brief** page, click **Prepare for Claude Design**. It writes three
   files into `design/<slug>/` in the checkout:
   - `BRIEF.md`: the brief.
   - `CONTRACT.md`: the folder contract above.
   - `INSTRUCTIONS.md`: what Claude Design must do. It designs every screen and state
     in the brief's states table, uses the claude.ai design system named in
     `design-system/` when there is one, and decides instead of asking. After each
     canvas publish it writes `canvas-url.txt` and the folder contract with its Write
     tool only, never shell commands. It ends with `DECISIONS.md`, a short list of
     decisions to confirm.
2. Start a `feature-designed` task and pick the brief under **Design brief**. From the
   command line:

   ```sh
   make task ARGS='"Build the home dashboard" --workflow feature-designed -v design_file=/Users/me/project/design/home-dashboard'
   ```

3. The **Claude Design** step starts an interactive session in that checkout:

   ```sh
   claude "/design Read design/<slug>/INSTRUCTIONS.md and follow it." --permission-mode acceptEdits --disallowedTools Bash
   ```

   It runs as an orchestrator terminal session. Click **Open Claude Design terminal**
   on the task page to watch it or type into it. The task page shows progress read
   from the output: canvas updates, the canvas URL, and whether Claude is working,
   idle or waiting for you. The step finishes when `design.json` passes validation,
   `canvas-url.txt` exists, both were written after the run started, and the session
   has been quiet for 20 seconds. It fails if Claude exits without finishing, or
   after 60 minutes (`-v claude_design_timeout_minutes=N`). **Continue** on a failed
   task resumes the same session, or runs `claude --continue` when Claude has exited.
4. **Design Approval** shows each screen from `design.json` in a sandboxed frame,
   with links to the canvas and `DECISIONS.md`. **Request changes** sends your text
   into the same Claude session, or starts `claude --continue` with it if Claude has
   exited, and waits for the folder again. **Approve** sets `design_file` to the
   folder, and the UX brief, plan and implementation use it as described below.

If Claude Code asks whether to trust the checkout, the task page says so. Answer it
once in the terminal tab. The orchestrator doesn't change Claude Code's trust
settings for you.

**Open in Claude Desktop** is the fallback when you don't want the terminal or it
fails. It opens `claude://code/new` with the same prompt and the checkout. The step
still finishes by watching the folder. Start the task with
`-v claude_design_launch=desktop` to skip the terminal entirely.

The default `feature` workflow is unchanged.

## What the agents do with it

1. **UX brief.** The UX agent reads the manifest, brief, tokens and screens, then
   writes `design_spec` in codebase terms:
   - every screen and element mapped to an existing component or pattern, with
     file:line evidence, or marked "new";
   - every design token mapped to the nearest project token;
   - the exact copy;
   - the states the design leaves out, filled with existing patterns and marked as
     its decisions.

   When the design conflicts with project patterns or accessibility, the project
   wins and the agent lists the deviation.
2. **Plan and implementation.** The architect and implementer only get
   `design_spec`, never the folder. They're told to build with the components and
   tokens it names, and not to copy markup, class names, inline styles or raw values.
3. **Visual check.** The saved graphs run no visual review; you compare the
   screens with the design by hand at acceptance. The code reviewer still flags
   copied markup or raw values. Workflows built by the task interviewer add a
   capture node for visual items: QA screenshots the changed screens and the
   matching `screens/*.html` files at the same widths, and the reviewer compares
   each pair. Where the task text and the screens disagree, the screens win unless
   the task names an explicit override.

## Access

When a task starts with a design, each role whose node reads `{{design_file}}`
gets the design-mode rules appended to its system prompt, for that task only. In
the built-in graphs, those roles are `feature-ux-designer` and `senior-ux-designer`.
Claude roles also get the folder as an extra readable directory, because tasks
usually run in a worktree while the design sits in the main checkout. Codex's
read-only sandbox can already read it. Saved agent profiles are not changed.

Stored `feature` and `feature-lite` graphs that still have the earlier Pencil
prompts are upgraded once at startup. Their `ux`, `plan`, `implement` and
`ux-review` nodes get the new prompts, and the earlier definition stays in the
workflow revision history. Custom graphs can opt in by referencing
`{{design_file}}` in a node's instructions.

## Where the interviewer's principles come from

The interviewer's prompt and the brief distill widely used design guidance. No
text is copied from these sources:

- Anthropic's [frontend-design](https://github.com/anthropics/skills/tree/main/skills/frontend-design)
  skill (Apache 2.0): grounding in the product, and avoiding generic AI styling.
- Vercel's [Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines)
  (MIT): states, forms, focus, targets, contrast and motion.
- Interview structure ideas from [Impeccable](https://github.com/pbakaus/impeccable)
  and designpowers' design-discovery skill.
