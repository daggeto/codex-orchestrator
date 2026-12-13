# Design system

Each repository can have a design system: a folder of rules, tokens and component
guidelines that designs, design briefs and agents follow. The orchestrator finds it,
shows it, and creates or changes it through reviewed tasks. The files in git stay
the source of truth; the orchestrator never writes them outside a task.

## Where it lives

By default the design system is `design-system/` in the repository, in the Claude
Design export layout, so Claude Desktop can open and refine it too:

```text
design-system/
  README.md                      index: what lives where
  project/design-system.json     manifest (v3, layout "files", title, lastChange)
  project/README.md              the rules: principles, content, visual foundations, iconography
  project/patterns.md            page and layout patterns
  project/changes.md             change log, newest first
  project/inventory.md           planned components, one line each, no folder yet
  project/tokens.json            color per theme, type, spacing, radius, shadow, size
  project/components/<Name>/     README.md guideline and preview.html
  css/tokens.css                 tokens as CSS custom properties
```

The orchestrator looks for, in order:

1. `design-system/project/design-system.json` or `design-system/design-system.json`
2. any `design-system.json` up to three folders deep, skipping `node_modules`, `.git`, build output and virtual environments
3. a hand-written `design-system/` folder with a `README.md` or `tokens.json`

## The repository page and the design system page

The repository page has a **Design system** card. It shows the title, when it was
last changed, the opening paragraph, the first three principles, a strip of color
swatches in your current theme, and token and component counts. Without a design
system it offers **Create design system**. Design system tasks in progress show
their status there too.

**View design system** opens the full page: every rules document, the component
guidelines, the planned components from `inventory.md`, and token tables with
swatches for each theme. The side column links to
the source folder, a **Request a change** form and the design brief page.

## Create or change it

Every create or change is a `design-system` workflow task in its own worktree:

1. **Direction.** The `design-system-architect` agent reads the code and any existing
   design system, then proposes a direction and asks questions. It marks each
   proposed component `now` (about six basics every screen needs, including the
   reference component) or `later` (everything else, often product-specific).
2. **Direction approval.** The approval panel lists the components with a choice
   for each: **Build now**, **List for later** or **Drop**. Answer the questions or
   ask for changes and the direction is revised, keeping your choices. **Approve
   and build** starts the build; open questions take the agent's stated defaults.
3. **Build foundation.** The architect writes the rules, patterns, `tokens.json`,
   `bundle.css` and the reference component, writes every "later" component into
   `inventory.md` as one line, adds a `changes.md` entry and updates
   `lastChange`. It never changes app code. Anything the app would need is listed
   as a follow-up.
4. **Write components.** The `design-system-writer` profile (Sonnet, medium effort)
   writes the remaining component folders from the reference, on a fresh thread.
   With seven or more components it starts up to four subagents on the same model,
   each writing its own component folders at the same time; the writer then merges
   their `bundle.css` additions, spot-checks their READMEs, runs the check and
   commits. A component that needs new tokens goes back to the architect.
5. **Advisory review.** `feature-ux-designer` starts from the check output and judges
   what a script cannot: specific, consistent rules, visible focus, drift from the
   reference and generic AI styling.
6. **Acceptance.** Open the unmerged version from the worktree page's **Preview
   design system** link, or the design system page's **Preview** link while the
   task runs. Expand a component with `preview.html` to see it rendered, or use
   **Open preview** for a full tab. Previews run sandboxed. Reply `approved` or
   describe fixes, then merge the worktree. Fixes go to the architect, who hands
   component rework to the writer.

## Planned components

Components are written when a feature needs them, not up front. When a feature's UX
brief uses a component that is only in `inventory.md`, it designs from that line
and ends with a "Design system follow-up" naming it. On the design system page,
select those components under **Planned components** and choose **Write
guidelines**. That starts an update task that writes their folders (documenting
the real app component when one exists) and removes them from the inventory.

To see what a run cost, run `make workflow-show ARGS="TASK_ID"`. It lists each
step's model, tokens, minutes and cost.

Both build steps use the design system tool instead of writing generated files or
helper scripts by hand:

```sh
python -m orchestrator.design_system_tools tokens design-system   # write css/tokens.css from tokens.json
python -m orchestrator.design_system_tools check design-system    # errors exit 1
```

`check` covers required files, valid JSON, a usage line on every token, a stale
`css/tokens.css`, unknown `var(--x)` references, component `README.md` and
`preview.html` files, inventory entries that already have a folder, and contrast. Contrast is measured for every color token that
lists the surfaces it sits on, for example `"on": ["surface", "surface-raised"]`:
4.5:1 for text and icons, 3:1 for borders and focus rings, or a token's own
`minContrast`.

The page offers three starting points, which become the first line of the task
prompt:

- **From the code** (`Mode: extract`) documents what the app already uses, with real paths, and points out inconsistencies.
- **From scratch** (`Mode: scratch`) defines a new visual language. Use it for new products or repositories without a UI.
- **Request a change** (`Mode: update`) applies one change and keeps everything else.

From the command line:

```sh
make task ARGS='"Design system from scratch (Mode: scratch)" --workflow design-system'
```

The workflow is a saved graph seeded on start, so you can edit it in the workflow builder.

## How the design interviewer uses it

Each turn of the design brief interview gets the design system in its prompt: the
rules, patterns, every token with its value and use, and each component's first
sentence, capped at about 20,000 characters. The interviewer treats it as the
source of truth. It doesn't ask what the design system answers, it uses the token
and component names in the brief's Visual direction, and it calls out conflicts. A
worktree without a design system falls back to the main checkout's.

The finished brief names the design system folder in its metadata and tells Claude
Desktop to follow it. Without a design system, the interviewer grounds the design in
the code and general practice, and the brief proposes token roles.
