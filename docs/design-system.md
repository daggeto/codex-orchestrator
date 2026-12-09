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
guidelines, and token tables with swatches for each theme. The side column links to
the source folder, a **Request a change** form and the design brief page.

## Create or change it

Every create or change is a `design-system` workflow task in its own worktree:

1. **Direction.** The `design-system-architect` agent reads the code and any existing
   design system, then proposes a direction and asks questions.
2. **Direction approval.** You answer the questions or ask for changes, and the
   direction is revised. Reply `approved` to build it; open questions take the
   agent's stated defaults.
3. **Build.** The agent writes or edits `design-system/`, adds a `changes.md` entry,
   updates `lastChange` and regenerates `css/tokens.css`. It never changes app
   code. Anything the app would need is listed as a follow-up.
4. **Advisory review.** `feature-ux-designer` checks contrast in every theme, token
   naming and usage, component guidelines and generic AI styling.
5. **Acceptance.** Preview the unmerged version from the **Preview** link on the
   design system page, reply `approved` or describe fixes, then merge the worktree.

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
