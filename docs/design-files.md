# Design files

`feature` and `feature-lite` can follow a design you prepared instead of having the
UX agent invent one. There are three steps:

1. Write a brief with the design interviewer in the orchestrator.
2. Design in Claude Desktop, which saves the result into a folder in the repo.
3. Start a task and pick that folder.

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
3. **UX review.** In `feature`, the advisory UX review rates fidelity to the design's
   intent and the use of project components and tokens. Pixel parity is not the
   goal. It flags any copied markup or raw values.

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
