# codex-orchestrator

Most multi-agent setups are demos. You spawn three agents, they chat at each other for 45 seconds, produce a wall of "I'll get right on that!" and "Great suggestion!", and nothing actually happens.

This is the opposite. Persistent agents with dedicated processes, strict prompts that reject noise, and workspace isolation so they don't step on each other. Codex instances run as WebSocket servers on their own ports. Claude sessions resume across turns. The orchestrator manages the lifecycle, routes work, and makes sure every response contains an actual deliverable; commits, test results, file changes, or a clear review decision.

```
┌──────────────────────────────────────────────────────────┐
│                     HTTP API (:8420)                      │
│  /api/agents  /api/send  /api/skills  /api/hitl  /events │
└────────────────────────┬─────────────────────────────────┘
                         │
│                    Orchestrator                           │
│  ┌──────────┐ ┌──────────┐ ┌─────┐ ┌──────┐ ┌────────┐ │
│  │ Registry │ │Supervisor│ │HITL │ │Skills│ │Handoff │ │
│       │                                                  │
│  ┌────▼─────────────────────────────────────────┐        │
│  │              Agent Registry                   │        │
│  │  ┌─────────┐  ┌─────────┐  ┌─────────┐      │        │
│  │  │ Codex   │  │ Codex   │  │ Claude  │      │        │
│  │  │ :9001   │  │ :9002   │  │ (proc)  │      │        │
│  │  │architect│  │implement│  │ planner │      │        │
│  │  └─────────┘  └─────────┘  └─────────┘      │        │
│       │                                                  │
│  ┌────▼────┐  ┌─────────┐  ┌──────────┐                │
│  │EventBus │  │SQLite DB│  │Workflows │                │
└──────────────────────────────────────────────────────────┘
```

## What's actually here

**Agents** run as long-lived processes. Codex gets a `codex app-server --listen ws://127.0.0.1:PORT` per instance. Claude gets subprocess sessions with `--resume` for persistence. Threads carry context across turns; you can send a follow-up message to the same thread hours later.

**Roles** define what each agent does. Architect reads the codebase and designs plans (read-only sandbox). Implementer writes code in the task workspace (workspace-write sandbox). Reviewer checks the work (read-only, must end with APPROVED or CHANGES_REQUESTED). QA runs tests. Planner decomposes tasks. All configured via TOML files.

**Supervision** is not a separate agent; it's how the orchestrator talks. Every response gets checked for deliverables vs noise. If an implementer says "I'll get right on that!" instead of producing file changes, the orchestrator sends a direct correction and retries. Reviewers that don't produce a clear decision get bounced back.

**Workspace isolation** via persistent Git workspaces. Tasks started in an existing worktree reuse its checkout and branch. Main-folder tasks create an isolated checkout when needed. All agents in a task use the same workspace; workflows and conversational turns hold a workspace write lease. Deletion requires a verified archive first.

## Install

Codex backends require `lsof` on PATH to verify listener ownership. Ports use
shared per-user locks in `~/.codex-orchestrator/ports`, including when services
use different projects or data directories. Occupied ports are skipped; startup
and reconnects require listener owners to be the spawned backend or verified
descendants in its process group. This supports npm launchers that spawn the
native backend as a child while keeping unrelated listeners excluded.

Project commands are available through Make:

```bash
make help                  # All commands with one-sentence descriptions
make workflow-run help     # Detailed help for one command, without running it
make install               # Create .venv and install the Python project (Python 3.12+)
make web-install           # Install frontend dependencies
```

Use `ARGS` for command arguments and `ORCH_ARGS` for global CLI options:

```bash
make start ARGS='--spawn-team architect --spawn-team implementer --spawn-team reviewer'
make send ARGS='architect "Design an auth system" --cwd /path/to/repo'
make workflow-run ARGS='feature -v task_description="Add OAuth login" --cwd /path/to/repo'
make status ORCH_ARGS='--config config.toml --log-level DEBUG'
make dev
```

`make start` starts immediately without prompts. Set the target project with
`--cwd`, choose role definitions with `--roles-dir`, and repeat `--spawn-team`
for initial agents. Roles are loaded from the explicit or configured directory
(global roles by default), plus the target project's `roles/` directory.

```bash
make start ARGS='--cwd /path/to/repo --roles-dir ./roles --spawn-team architect --spawn-team implementer --spawn-team reviewer'
```

Run `make stop` from another terminal to stop this checkout's API, Vite dev server,
and preview server, including services left running after their terminal closed.
This interrupts active tasks and shuts down the API's agents. It checks process
ownership and waits for shutdown without force killing. For custom ports, use
`make stop ARGS='--api-port 8421 --web-port 5174'`. See `make stop help` for options.

Keep the service terminal open and submit a task from another terminal:

```bash
make task ARGS='"Add search to the transactions page"'
make task ARGS='"Add OAuth login" --workflow feature'
```

`make task` connects to the running service, uses its target project, and starts
task-owned workflow agents. It defaults to the small-change
workflow with local edits and commits. Select `--workflow feature` for planned work,
then run `pr-completion` to publish a PR/MR and verify CI. Other inputs use `-v KEY=VALUE`;
`--cwd` overrides the target project for that task.

The command prints a run ID and waits for the result. Ctrl+C closes the task
client while submitted work continues; Ctrl+C in `make start` stops the service
and its agents. The API uses port 8420 by default. When starting with
`--api-port 8421`, submit tasks with `--api-url http://127.0.0.1:8421`.
Task submission requires the API to be enabled.

`make send` and `make workflow-run` manage their own orchestrator lifecycle;
use `make task` to submit work to the running service. `make task help` displays
all task options without starting agents or submitting work.

The catalog in `scripts/commands.py` supplies Make targets and help text from one
source. `AGENTS.md` instructs coding agents to update it whenever commands or
their behavior change. Help needs only Make and Python 3; execution uses the local
`.venv` when available. Override executables with `PYTHON`, `ORCH`, or `NPM`.
Arguments use shell-style quoting but do not evaluate shell expressions. Any
command followed by the separate `help` goal only prints documentation.

```bash
git clone https://github.com/zm2231/codex-orchestrator.git
cd codex-orchestrator
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
```

Needs `codex` CLI for Codex agents and/or `claude` CLI for Claude agents.

## Usage

```bash
# Start with a team
orch start --spawn-team architect --spawn-team implementer --spawn-team reviewer

# Talk to agents by role
orch send architect "Design an auth system for this project" --cwd /path/to/repo

# Supervised mode (rejects filler, enforces deliverables)
orch supervised-send implementer "Fix the N+1 query in user list" --cwd /path/to/repo

# Run a multi-agent workflow
orch workflow run feature -v task_description="Add OAuth login" --cwd /path/to/repo

# Skills (reusable prompt templates with verification)
orch skill run code-review reviewer -v diff="$(git diff)" --cwd /repo
orch skill run investigate-bug architect -v bug_description="OOM on large uploads" --cwd /repo
```

## Roles

| Role | Backend | Sandbox | What it does |
|------|---------|---------|-------------|
| architect | codex | read-only | Designs, plans, reviews architecture |
| implementer | codex | workspace-write | Writes code, runs commands, commits |
| senior-ux-designer | codex | read-only | Assesses source before planning and reviews implementation UX |
| reviewer | codex | read-only | Source approval against UX and architecture criteria; must produce APPROVED or CHANGES_REQUESTED |
| qa | codex | workspace-write | Runs tests, verifies fixes, checks regressions |
| planner | claude | read-only | Decomposes tasks into work items with priorities |

Role files seed **agent profiles**. Open **Agent profiles** in the web app to
change an agent's provider, model, effort, permissions and instructions. Edited
profiles keep your changes when the files change, and you can reset a profile to
its file, import a role TOML, or export one. Running tasks keep the settings they
started with. `provider = "claude"` or `provider = "codex"` in a role file picks
the backend (`backend` still works).

### Providers

Every model backend implements `orchestrator.providers.Provider`. The contract
covers capabilities (effort levels, sandbox modes, thread resume), suggested models,
a JSON Schema for provider-specific options, and `create_agent()`. The agent must
translate its stream into the normalized events in `orchestrator/protocol/events.py`.
Codex and Claude are built in. Another package can add a provider through the
`orchestrator.providers` entry point group:

```toml
[project.entry-points."orchestrator.providers"]
gemini = "my_package.provider:GeminiProvider"
```

Profiles use provider-neutral settings. Sandbox `read-only`, `workspace-write` and
`danger-full-access` map to Claude permission modes `plan`, `acceptEdits` and
`bypassPermissions`. `effort` maps to Codex `model_reasoning_effort` and Claude
`--effort`.

## Workflows

### Build your own

Open **Workflows** in the web app and add agents one at a time. Each agent picks a
profile and gets instructions. Then connect it to other agents:

- **Hands off to**: the next agent continues from this result, either when it
  finishes or on a specific status.
- **Is reviewed by**: the reviewer returns `approved` to continue or
  `changes_requested` to send findings back.
- **Consults**: an advisor gives read-only advice before this agent works.

Each connection can carry a note explaining the relationship, and both agents see
it. Instructions can use `{{task}}`, `{{<node>.summary}}` and
`{{<node>.outputs.<key>}}`. Add a **question for me** step to pause for your input.
Saved workflows appear in every workspace's task composer.

Every agent in a custom workflow speaks the same protocol, so you can swap the
profile behind any step without changing the workflow. Each agent receives an
assignment, a JSON context with upstream results, and a response contract. It must
end its reply with one fenced `orchestrator-result` JSON block containing
`status`, `summary`, `outputs`, `findings`, `artifacts` and `questions`. An invalid
block gets up to two repair turns. `needs_input` asks you the questions and
continues. The web conversation view shows the block as a result card.

Built-in pipelines:

- **small-change** (task and web default): prepare checkout → implement → combined review (skipped for small, low-risk changes) → one fix with verification → asks you if findings remain → recorded summary. No publication.
- **feature** (editable graph, seeded on first start): Claude UX brief → Codex technical plan → developer plan approval → Codex implementation ⇄ Claude code review (with an optional architect escalation) → automated checks (failures return to implementation) → advisory Claude UX review → developer acceptance. Local only; run `pr-completion` afterwards to publish. Each author's work is checked by the other model family.
- **pr-completion**: review committed branch changes, push to an existing/new
  PR/MR, poll CI, repair failures, review and push again until green

Use `small-change` for routine changes to existing behavior. Implementer and
reviewer use medium reasoning effort and reuse their conversations across revisions. A review gets one fix round; if it still requests
changes, the task asks you to continue, guide, approve or stop. The review is skipped when
the committed change is small and low-risk: at most 3 files and 50 lines, no deletions, and
nothing touching auth, secrets, data, dependencies or deployment (`workflows/review_skip.py`). There is no separate UX assessment, architecture plan, or model
summary. The full task diff is still reviewed after a revision.

Small tasks have one clear outcome, straightforward acceptance criteria, a localized
change using existing patterns and contracts, and a diff one reviewer can assess
comfortably. More than five implementation files across the full task diff is a
scope checkpoint, not a hard limit: the implementer explains why the work remains
small and continues if those conditions hold. File count alone does not trigger escalation.

Before editing, the implementer must stop if the change needs a schema migration,
new background service or recovery system, substantial public contract or architectural
changes, or broader dependencies or separate design decisions that break those
small-task conditions. It reports the blocker, smallest safe
alternative, and larger proposal with `SCOPE_ESCALATION`. The workflow routes
that marker to a saved failed checkpoint without invoking review or expanding
scope. Unresolved review after 10 source revisions also stops there. An unclear decision stops immediately without requesting an implementation revision.
The blocking reviewer explains the remaining defects, impact, required fixes, and
why they remain unresolved based on the available revision history. Its final
feedback appears in the saved report and failure message.
Scope reports include proposed standalone prompts, context, required inputs, and
recommended workflows. The task page separates work that fits the requested workflow
from broader follow-up work. Fill in any required answers and choose **Start this task**
for each proposal you want to run. Each starts a separate task in an isolated worktree
from repository Main, with publication disabled and independent copies of source
attachments. Unavailable attachments block creation. Source worktree changes are not
automatically copied. The page displays a link to each accepted task and retains it
after reload; retries recover the same task rather than creating a duplicate.
Old reports without a structured split must be reviewed and submitted manually.
Continuing a stopped checkpoint does not reset the source revision count.

The `small-change` recipe offers the same scope guidance in an implementer agent
conversation. It does not enforce the workflow's review or revision limit.
Restart the orchestrator service to load the new workflow and recipe. Existing
tasks retain their saved workflow and role configurations.

This bounds model invocations, not dollars or tokens. Task-wide usage accounting,
spending limits, and interruption during a turn remain separate work.

Manual acceptance, when requested: submit a small UI change with the default
workflow and confirm only implementer/reviewer participate; request a schema
migration and confirm escalation stops before editing; confirm a rejected
revision returns to implementation until approval or the tenth revision. After
the tenth rejected revision, confirm no eleventh repair runs and the saved report
identifies the blocking reviewer and includes its explanation. Check that `feature` remains
selectable for larger work.

Use `pr-completion` for finishing committed work or repairing an existing PR's
CI. It automatically starts task-owned implementer and reviewer agents, polls through
provider CLIs without model turns, and supports resuming an interrupted run.
See [usage, examples and manual validation](docs/pr-completion.md).

```bash
orch workflow run pr-completion --cwd /path/to/repo \
  --roles-dir /path/to/codex-orchestrator/roles \
  -v task_description="Fix the preview build and get CI green" \
  -v required_checks=Vercel
```

Feature tasks automatically include `senior-ux-designer`. This read-only role
plans the experience first: flows, interactions, recovery states, accessibility,
and numbered acceptance criteria in `ux_assessment`. The architect consumes that
plan and defines the technical implementation, contracts, ownership, concurrency,
and lifecycle safeguards. Feasibility conflicts and tradeoffs belong in planning.

The implementer receives both plans. Code review checks the original request and
both sets of criteria, including whether a plan itself misses the intended outcome.
Routine revisions go directly from implementer back to code reviewer. They do not
repeat UX or architecture review. The reviewer requests a scoped specialist
consultation only for material experience or technical decisions, using a final
`CONSULT_UX` or `CONSULT_ARCHITECT` marker instead of a review decision. Consultation
advice returns to the reviewer, who decides whether implementation needs changes.
The same specialist cannot be requested repeatedly for the same commit.

Substantial UI changes can receive one final UX report after code approval. The
UX plan or reviewer requests it with `FINAL_UX_REVIEW_REQUIRED` on its own line.
Routine and backend-only changes can skip this pass. Before the report, QA tries
to start the app from a disposable detached copy of the task commit and capture
screenshots at 1280 and 390 pixels wide, plus an axe accessibility scan when
available. The screenshots are stored under `~/.codex-orchestrator/ux-evidence/`
and attached to the report turn as images. If the app cannot start, the report
proceeds from source and lists visual checks as outstanding validation.

The report rates each UX criterion as met, unmet or not verifiable. It is advisory:
even substantial violations are recorded as prioritized unresolved follow-up work,
with file/line evidence, user impact and suggested fixes, and the completion
report lists them. It never requests another implementation cycle and does not
gate publication.
`ux_report_text`, `ux_report_status`, and `ux_report_commit` identify this evidence;
they are separate from the code review decision and are not UX approval fields.

The completion report combines the implementation, code review, consultations,
and any final UX report without another architect assignment. It is visible on
the task page and included in new PR/MR descriptions. Source inspection does not
establish visual or usability acceptance; outstanding validation stays explicit.

Built-in workflow roles wait for turn completion without an elapsed-time limit, so
long planning or implementation turns keep running. In role configuration,
`max_turn_seconds = 0` disables the limit; a positive value opts into a hard timeout.
Explicit timeouts, backend errors, and incomplete turns fail their step instead of
starting review. Cancellation and workflow step budgets still apply.
Task handoffs and reviews use committed source and preserve existing local edits. Branch or commit changes invalidate the handoff; unrelated local edits do not.
Preserve those edits when resuming. Existing workspace leases serialize orchestrator tasks;
external tools must not edit the task checkout during review. Explicit task workspace
selection takes precedence over generic role worktree instructions.

The workflow assistant checks failed handoffs and assesses changed checkouts against
the saved plan. Eligible recovery gets up to three actions within ten minutes,
preserving completed work and explicit approval gates. Source repairs return to
review; uncertain side effects and unresolved blockers show specific next steps.
Task and workspace pages retain attempt history, support older-history paging, and
offer Retry recovery for a new bounded cycle. See [workflow assistant](docs/workflow-assistant.md)
for recovery limits, retry contracts, and manual acceptance steps.

The existing step budget and pause behavior remain in place. Runs predating reviewer-only approval can continue with their workspace, implementation, plans, and implementation conversations preserved. Old review gates and later stages resume at a fresh reviewer approval; unfinished preparation or implementation continues from its saved step. Saved approvals are invalidated, and Continue authorizes fresh final checks and a bounded repair cycle.
Other definition changes can continue when the saved step still exists.

Implementation workflows stay local. To publish, run `pr-completion` on the task's
branch: it reviews the committed changes, pushes to an existing or new PR/MR, polls CI
and repairs failures until green. See [docs/pr-completion.md](docs/pr-completion.md).

## HTTP API

Runs on `:8420` with `orch start`. REST endpoints for everything, plus SSE event stream at `/api/events`.

```bash
# Spawn an agent
curl -X POST http://127.0.0.1:8420/api/agents -d '{"role": "architect"}'

# Send a message
curl -X POST http://127.0.0.1:8420/api/send/implementer \
  -d '{"message": "Add input validation", "cwd": "/path/to/repo"}'

# Check worktree diffs
curl http://127.0.0.1:8420/api/workspaces/{id}/diff

# Inspect local-main merge eligibility and the latest persisted outcome
curl http://127.0.0.1:8420/api/workspaces/{id}/merge

# Stream all events
curl -N http://127.0.0.1:8420/api/events
```

## What it looks like in practice

Ran the orchestrator against a TODO API with intentional bugs. Three agents, three ports, one repo:

1. **Architect** (read-only, port 9001, 64s): analyzed the codebase, found ID reuse after deletion, missing input validation, no auth on DELETE, stub tests with no real coverage
2. **Implementer** (workspace-write, port 9002, 142s): worked in an isolated worktree on branch `orch/8bef2a4f/fix-bugs`, added validation and error handling, wrote 9 tests, committed `f1c44cb`
3. **Reviewer** (read-only, port 9003, 82s): reviewed the diff against the original findings, found 2 HIGH issues the implementer missed (auth still absent on DELETE, non-object JSON payloads crash the validator)

The worktree stays on its branch until merged. The reviewer's feedback would loop back to the implementer in the normal workflow.

## Project structure

```
src/orchestrator/
├── core.py          # Main orchestrator
├── supervision.py   # Noise detection, deliverable verification
├── hitl.py          # Human-in-the-loop approval gates
├── skills.py        # Composable skill templates
├── handoff.py       # Context transfer between agents
├── prompts.py       # Strict role prompt templates
├── workspace.py     # Git worktree isolation
├── agents/          # Codex (WebSocket), Claude (subprocess), registry
├── protocol/        # JSON-RPC types, stream events
├── workflows/       # DAG engine, step types, built-in pipelines
├── state/           # SQLite persistence
├── events/          # Async pub/sub bus
└── api/             # HTTP + SSE server
```

See [GUIDE.md](GUIDE.md) for the full reference.

## Repositories, tasks, and agent conversations

Start the service from the target repository, then the web app from this checkout:

```sh
make start ARGS='--cwd /absolute/path/to/repository'
# In another terminal:
make web-install
make dev
```

Open the loopback URL printed by Vite, usually `http://127.0.0.1:5173`.
Development and preview servers proxy `/api` and `/health` to port 8420.
The compact sidebar groups tasks by repository, with workspace labels beneath titles.
Open `#/tasks` for the complete paginated list and use **Open tasks** to find older
unfinished work. `#/tasks?tab=archive` shows archived tasks with Restore controls.
Participant chips inside each task select one agent conversation at a time; agent
links include explicit task context. Hash routes support reload and back navigation. The service monitor is available at `#/monitor`.

The interface uses shadcn/ui's Base UI primitives and Nova style, with neutral
surfaces and compact task navigation. **Light mode** / **Dark mode** in the top
bar changes appearance. Dark is the default. The browser remembers the choice
under `orchestrator.ui.theme.v1` and observes changes in other tabs. If storage
fails, the current theme stays available in memory.

On narrow screens, **Open navigation** opens a Base UI Sheet. **Close navigation**
and Escape return focus to its trigger; choosing a destination focuses its page.
Worktree removal uses an Alert Dialog with Cancel focused first. Removal
acceptance and cleanup progress are shown separately. shadcn attribution and its
MIT license are included in `web/public/third-party-notices.txt`.

Metadata failures offer Retry for each settings resource. Stale task data blocks
submissions while keeping drafts editable. Saved request recovery uses the same
identity and payload; checking a task, message, plan action, continuation, restart,
or recovery request is an explicit action. Reload and storage events do not start
work. Storage warnings identify recovery that is available only in memory.
Plan summaries are a reading aid: save and approval still use the complete saved
Markdown revision. Revision conflicts retain edits and require reconciliation.

Manual acceptance checklist (also see `docs/plans/web-ux-refactor.md`):

- At 320px, 200% zoom, and desktop in both themes, check long titles, multiple participants,
  approvals, failed tools, archived task restore, and clear Working / Ready /
  Waiting for me / Finished states. Read earlier history during updates and use
  New messages to return to the bottom. Check contrast and screen-reader status
  announcements; routine activity must stay quiet.

- On desktop and a narrow mobile viewport, open repositories, Main/worktrees,
  tasks, agents, and `#/monitor`. Check active navigation, direct URL reload,
  browser Back, and long paths. Open mobile navigation with the keyboard, check
  that Tab stays inside it, and use Escape to return focus to its trigger.
- Switch both themes and reload. Check forms, errors, status labels, and code
  readability. In browser storage tools, try an invalid theme value and confirm
  that reload returns to dark.
- Register a Git repository using the folder picker. Check root selection,
  parent/subfolder navigation, and an unavailable or disallowed folder error.
- In a disposable repository, submit a workflow and an agent conversation.
  Check checkout selection, optional/required publication summaries, role/model/
  effort/recipe settings, and disabled controls during submission. Switch
  workspaces and reload to check separate drafts. Page through task history;
  archive and restore a finished task, then check confirmed worktree removal only
  on a disposable worktree. These are separate operations.
- Continue an agent conversation, answer a pending approval/input request, and
  use completion/cancellation controls. Leave an execution result or action
  detail expanded across polling updates. Check that long code lines scroll
  within their block and raw HTML or unsafe links remain inert.
- In the monitor, select each resource type and a branch diff. Check event
  following and gap warnings. With no valuable tasks running, interrupt and
  restore the API/stream: connection and stale labels must be explicit, stale
  continuation/restart controls disabled, and recovery must retain data and
  request identifiers. Review the continuation/restart explanations before
  exercising either action on a disposable run.

The sixteen technical criteria, fourteen UX criteria, deviations, and validation gates are mapped in [docs/ui-refresh.md](docs/ui-refresh.md).
Source review, automated tests/typecheck/build, manual acceptance, and provider
CI are separate gates. The appearance implementation has not run automated or
browser acceptance checks; the checklist above is for the reviewer to execute.

If repository navigation or the folder picker reports a missing repository API,
the service on port 8420 may still be running older code. After active tasks finish,
stop it with Ctrl+C in its terminal and run `make start` from the current checkout
with the same project and configuration options. Service shutdown stops its agents.
Reload the web page after restarting.

Choose **Add repository** to browse Git folders on the service machine. This
registers the repository and discovers its existing worktrees without creating
one. By default browsing is restricted to the service user's home and the target
project's parent. Set `browse_roots = ["/absolute/projects"]` in the service TOML
to choose different roots. Canonical paths outside those roots are rejected.
Browser mutations require a loopback Host and a trusted Origin. Configure
`browser_origins` for a different local frontend port; remote authentication is
outside this feature's scope.

Opening a repository shows a fresh task composer with Main selected. Opening a
worktree shows its composer and paginated task history. Each workspace keeps its
own browser draft. A worktree is created only when execution requires isolation;
selecting an existing worktree always reuses it, without switching branches.
Main-folder execution can be selected explicitly. All workflow roles share the
resolved checkout. Workspace leases serialize workflows and conversational turns
in the same checkout. Different workspaces can execute concurrently.

### Interviewer and missions

Start new task opens the Interviewer by default. It is one ongoing chat per
checkout: ask a question, think an idea through, have something changed, or plan
bigger work and start it. The server keeps the conversation and runs each answer,
so you can leave the page. When you come back it shows what the interviewer is
doing, or the finished answer. Stop ends an answer early. If the backend stops in
the middle, the chat says so and offers Try again. Chats from older versions move
over from the browser the first time you open the page.

The interviewer has full access. It edits files in the checkout, runs commands as
your user without a sandbox, and uses the network. It is told to commit only when
asked and to ask before pushing, merging or deleting; those are instructions, not
technical limits. While another agent works in the same checkout, it only gets
reading tools. To make it read-only for good, set the `task-interviewer` profile's
sandbox to read-only on the Agents page.

Ask for a plan, or for work to be started, and it writes a task plan that the
server validates: dependencies, model and effort choices and human `done_when`
signals. The page shows the plan as a diagram with Start, Change something and
Open in Advanced. Telling the interviewer to start it does the same as Start.

The interviewer never uses saved workflows. For every workflow item it builds the
graph itself from agent, human and capture nodes: which steps run, in what order,
which profile fills each, and the model and effort each uses. It aims for speed, so
the usual shape is a Codex implementer and one Claude review. One rule is enforced:
profiles that write to the checkout run on Codex (mechanical work), read-only
profiles run on Claude (thinking).

Orch runs the repository's own Playwright tests after every workflow step that
changes UI files, before review. Agents write the tests and never plan a step for
them; see [UI tests](docs/ui-tests.md).

Items built from a design folder also get one cheap visual check: a capture
node between implement and review. QA screenshots up to three named screens at one
or two widths. When the item builds from a design folder, QA also renders the
matching design screens at the same widths, and the reviewer compares each pair and
requests changes for material differences. The interviewer skips the check for
trivial visual changes such as copy, an icon or one colour, and for backend work,
and says why in the plan's rationale. The orchestrator installs its own copy of
Playwright with Chromium once, in `tools/playwright` under the data folder, and QA
always uses that, because QA works in a fresh checkout without `node_modules`. The
task worktree's installed `node_modules` folders are cloned into that checkout, the
capture thread may use local ports and has no desktop tools (MCP servers, plugins,
computer use), and Chromium runs outside the agent sandbox, because it cannot start
inside the Codex macOS sandbox. QA does not write Playwright code: it writes a JSON
list of shots with the dev server command, and the orchestrator's capture runner
starts the server, waits for it, takes the shots and stops it. QA prefers a mock or
demo mode the repository documents, because it needs no backend. When there is none
and the repository's
main checkout already runs local servers (for example its API with your real data),
QA starts only the task commit's UI and points it at that backend, so screens that
need real records can render. The runner then blocks every non-GET request the page
sends, so your live data is only read. Design screenshots alone don't count as a
capture. The target repository is never changed. Only if
that install fails does the node report the reason once, and the run continues.

The built workflow lives only in that task's settings and stays out of workflow
lists. Save as workflow on the task makes it permanent, together with any new
profiles it uses. Every built workflow is also listed on Rated workflows, with
the tasks that ran it and their cost and agent time. Mark one good or bad and say
why; the interviewer reads the latest rated workflows as examples to copy or avoid.

A plan with more than one item starts as a mission of linked tasks. Items that
wait for nothing start right away, each in its own worktree from the main
checkout. A dependent item branches from its first upstream item, and starting
it early is refused with what it waits for. Each agent item carries only its
own Done when lines, so a backend item is never judged against UI criteria.

A human design step names the `design/<slug>/` folder it creates. The mission
page shows Waiting for design until that folder exists in the interview or main
checkout, then Design incomplete with what is missing (a valid `design.json`,
every screen it lists, `BRIEF.md`, `tokens.json`, or a minute without changes).
Once the folder is complete, or you mark the step done, a feature item that
depends on it gets that folder as its design. The mission page also shows live
item statuses, Start and Mark done actions, task links and the suggested merge
order. The main checkout page lists the repository's missions, and the overview
shows the active ones.

A step whose task failed, or that you want to run differently, has Replace task.
Use another task links a task you already have to the step. Tasks split off from
the step's task by scope recovery are listed first. Start over submits a fresh
task from the mission plan. Either way the old task is left as it is and stays in
the step's history, and steps that wait for this one build on the new task. A
done step cannot be replaced.

### Advanced composer

The Advanced composer is the original task form. Choose Workflow or Agent
conversation. Conversations support a role, model,
Codex effort, and a recipe from the existing skill registry. A skill may include
optional `settings` with `model` and `effort`. The task snapshots the effective
configuration, including the recipe prompt. Defaults apply first, then role,
recipe, and explicit choices. Selecting a recipe does not start a workflow.
Roles loaded by the service are never modified by task settings.

Task pages show status and phase, the participating agents, workflow attempts,
parallel parents and dependencies, and pending user input. Agent pages show
persisted messages and expandable action output. Markdown uses react-markdown
with raw HTML disabled, and Shiki renders code tokens as React elements with
on-demand grammars. Conversation records come from SQLite, including cursor
recovery after disconnected previews. Browser storage contains drafts only.

Agent conversations stay open between turns. Continue on the task page after a
reload or service restart, then choose **Mark complete** when finished. An active
turn must finish or be cancelled before completion. Completed tasks reject new
messages. Navigation and browser disconnects leave accepted work running. Service
startup reclaims execution only when its recorded process owner has stopped,
then marks it interrupted and expires its input requests. Live owners retain their
workspace leases. A dead service owner is insufficient to reclaim a lease while
its backend process group is alive or shutdown cannot be verified. Pre-upgrade leases without ownership evidence are retained for
manual inspection. Startup never replays commands. Saved backend sessions resume only after a new message.
Backend session retention and installed CLI credentials are still required.
Legacy `make send`, `make agent-send`, `make supervised-send`, and `make skill-run`
start the selected saved agent on demand inside a tracked task with a workspace
lease. These commands require a Git checkout and reject unavailable workspaces.
Task-owned agents use task messaging. Legacy task pages retain their agent and
thread participation, show only that task’s transcript, and resume interrupted
turns through the saved direct or supervised adapter. Work-item assignments use
the actual saved turn outcome; failed turns leave the conversation open for retry.
An agent owned by another live service must receive messages through that service.

Feature tasks default to local edits and commits. **Create draft PR/MR** enables
publication and CI/deployment monitoring. `pr-completion` requires publication.
Publication resolves the original source branch and any existing PR/MR target
before creating an isolated checkout, and preserves that request for publication.
`make task` and `make workflow-run` use the same task lifecycle as the browser.
The legacy project and workflow endpoints remain adapters; new integrations use:

- `GET/POST /api/repositories` and `GET /api/filesystem/directories`
- `GET /api/repositories/{id}/workspaces`
- `GET /api/workspaces/{id}/tasks?before=...&limit=50`
- `GET /api/tasks?archived=exclude|only|all&limit=50` with optional `repository_id`,
  `workspace_id`, `status` (including `open`), and descending `before` cursor;
  returns `{tasks, next_cursor}` with a cursor only when another page exists.
  Workspace history supports the same filters and defaults to all archive states.
- `POST /api/tasks/{id}/archive` with `{archived: boolean}` returns `{task}`;
  invalid bodies return 400, missing tasks 404, and unfinished archive attempts 409.
- `POST /api/tasks` with `workspace_id`, `prompt`, `kind`, `settings`,
  `isolation` (`auto`, `always`, `never`), and optional `idempotency_key`
- `GET /api/tasks/{id}`, `POST /api/tasks/{id}/messages`, `/complete`, `/cancel`
- `POST /api/input-requests/{id}/resolve` with `response`
- `GET /api/agents/{id}/events?after=0&limit=200`
- `DELETE /api/workspaces/{id}` and `GET /api/workspaces/{id}/archive`
- `GET /api/workspaces/{id}/merge` for local-main eligibility and latest operation
- `POST /api/workspaces/{id}/merge` to accept an idempotent local merge
- `GET /api/workspaces/{id}/merges/{operation_id}` for its persisted outcome

Submission returns 202 with a task ID and status URL. Retrying the same key and
payload returns the same task; changed payloads conflict. Missing resources return
404, invalid input returns 400, and lifecycle conflicts return 409. Directory and
checkout paths are resolved by the service rather than trusted from task settings.
Older records are attached only where saved checkout and ownership evidence exists;
ambiguous runs and globally reused agents remain accessible through the legacy APIs.
Schema migrations are additive and versioned; back up the SQLite database before
upgrading an existing installation.

**Archive task** organizes a completed, failed, or cancelled task independently of
its workspace. Archive and Restore persist across service restarts and preserve
execution status, agents, messages, leases, and checkout files. Unfinished tasks
must be completed or cancelled before archiving. Restoring a task never recreates
a removed worktree. Legacy messages with uncertain item identity are retained
separately, so older recordings may show duplicate text rather than lose content.

**Remove worktree** asks for confirmation, blocks new work, cancels its execution, stops owned
agents, including legacy sessions whose thread directory belongs to the checkout,
and awaits shutdown of backend and command process groups. A live execution in
another service blocks deletion. It flushes history and captures tracked, untracked, and ignored files, a Git
bundle, task settings, workflow steps, messages, and actions. Archives are stored
outside the checkout in `<data_dir>/archives/<archive_id>/` with private permissions.
Symlinks are preserved as links. File hashes, bundle validity, the saved manifest,
and checkout stability are verified before Git removes the checkout. Database
history and branches are retained. Main folders cannot be deleted this way.

A failed stage retains the checkout and reports the failure in workspace history.
Retry after resolving it. After its recorded owner stops, an incomplete operation
is marked interrupted; retry can reconcile an already removed checkout against its saved
verified archive. Submodules, Git LFS, and special filesystem entries currently
block removal because complete capture is unsupported. Staged changes also block
removal because the archive does not preserve index-only content; commit or unstage
them before retrying. Archive restoration UI is
outside scope. Restore manually into a fresh folder using `history.bundle` and the
checkout files; never use an old worktree `.git` pointer as a restored Git repository.
Archives may contain ignored secrets and should be handled as private backups.

Implementation and validation are separate. The task ownership and archive tests
are in `tests/test_task_ownership.py` and `tests/test_archives.py`; they do not launch
agent backends. When validation is requested, run the appropriate gates once:

```sh
make test-python
make typecheck
make build
make test
```

Stopped runs in Monitor and on the task page offer **Continue workflow**
alongside **Start over as a new task**. Continue retries the unfinished step in
the same task and run, retaining saved outputs, branch, workspace, and agent
threads. Backends that can't resume a thread after a service restart (Claude)
start a fresh conversation for that step; step messages already carry the
assignment and earlier results. Completed top-level steps are skipped;
an unfinished step (including its nested steps) may repeat partial actions.
Restore the Codex allowance before continuing after a usage limit. Continuation
preserves the original publication policy, so it can push or publish if enabled.
Start over creates a separate task that runs every step again from its original inputs.

The engine checkpoints outputs and the next step together, and saves thread
identity before sending an agent request. Continuation uses
`POST /api/workflows/runs/{run_id}/continue` with a client-generated `request_id`.
Repeating the same request ID returns the original acceptance without executing
again. Concurrent different requests cannot claim the same stopped run. Previous
errors and continuation requests remain in the run's `state.continuations`.
No database migration is required. Checkpoints are saved in the existing state.

Workflows pause when their step budget is reached. In Monitor, choose
**Allow 20 more steps and continue** to approve another block of 20. Each approval
is persisted with the continuation request; retries do not grant extra steps.
Existing limit-failed runs with saved checkpoints can use the same action. API
clients must send `additional_steps: 20` with the continuation request when the
budget is exhausted. Pausing preserves the next step and conversation history.

Continuation uses the current workflow definition even if it changed since the run
started, provided the saved step still exists or has a supported review migration.
Runs predating reviewer-only approval keep completed implementation and plans;
old review gates and later stages return to fresh reviewer approval before completion
or publication. Continue authorizes fresh final checks while retaining earlier QA evidence.
It rejects unknown review policies, missing saved steps without a migration, missing workspaces, and
changed task branches. Saved Codex threads are resumed;
if unavailable, the step fails visibly rather than dropping conversation history.
Other backends require their saved conversation to remain in the running agent.
Older failed runs may continue at their recorded failed step using saved outputs,
but have no saved agent-thread checkpoint and start a new conversation. Older
interrupted runs and preparation failures without a reliable checkpoint must be
inspected and restarted instead. A step's external side effects and its checkpoint
cannot be committed atomically, so inspect partial changes before retrying.

Manual acceptance: interrupt a feature run during implementation or let an agent
hit its usage limit. Restore allowance, choose Continue workflow, and verify the
same run, task branch, and workspace proceed from implementation without planning
again. Repeat after restarting the service to check saved Codex thread recovery.
Retry a continuation request with the same ID to confirm it does not start another
execution. Check that a completed run cannot continue and Restart still starts over.

Manual acceptance still requires the real installed backends: migrate an existing
store and restart twice; start two tasks in one worktree and check serialization;
continue an agent conversation after reload/restart; inspect workflow retries and
parallel steps; answer input once and reject a duplicate; disconnect/reconnect and
check persisted output; archive a dirty worktree containing ignored files and an
external symlink. Simulate capture failure and confirm the checkout remains.
Verify that completed and archived history stays readable and that Main deletion
and mutations from an untrusted browser Origin are rejected.

Manual acceptance for the feature graph: run a UI feature and confirm the Claude
UX brief and Codex plan reach developer plan approval, and that requested plan
changes return to the architect. After approval, request a code revision and confirm
it returns to the implementer and then to code review. Have the reviewer escalate a
material architecture question and confirm the advice returns to the reviewer. Make
a check fail and confirm the fix goes through review again before checks rerun.
Confirm the UX review is advisory, and that acceptance feedback returns to the
implementer. For a backend-only task, confirm the UX steps stay brief.


### Test instances

On an active worktree, **Start test instance** previews the checkout with fresh
data. Orchestrator worktrees keep the native Python/Vite runner; install their
frontend dependencies with `make web-install` first. Other repositories use
Docker Desktop, OrbStack or Colima with the Docker Compose plugin.

Open the header **Assistant (⌘J)** and choose **Set up Docker** to use the read-only
`dev-environment` agent. It reads the code
and proposes files; nothing is written until you choose **Apply to checkout**.
**Edit Docker setup** opens the files directly and reports Compose validation
errors when you save. After a failed start, the Assistant offers **Ask the agent to fix** with
the last instance log lines attached as removable context. The setup panel is also available on Orchestrator
worktrees, whose Start action continues to use the native runner.

Keep setup files in `.orch/dev/compose.yaml` and referenced Dockerfiles in the
same folder. Use `build.context: ../..` for the repository root and
`build.dockerfile: .orch/dev/Dockerfile` relative to that context. A
`Dockerfile.dockerignore` next to the Dockerfile can exclude host dependencies
and secrets from the build. Dev servers inside containers must bind `0.0.0.0`.

Publish individual TCP container ports through Compose `ports`. Orch replaces
fixed host ports with separate reserved ports bound to `127.0.0.1`, one per
published port. Every worktree has its own `orch-<workspace-id-prefix>` project.
Omit `container_name`, host networking and external volumes/networks. Explicit
resource names are removed so projects cannot share them. Use labels
`orch.open: "true"` on the primary service and `orch.health: "/health"` for an
optional HTTP readiness path (default `/`). Without `orch.open`, the first
published service by name is primary. Always mark the primary when several
services publish ports. All published service URLs appear in the rail. Open test
app opens the primary service root; `orch.health` is used only for readiness.
Successful one-off migration or seed containers may exit with code 0; services
that publish ports must keep running.

Orch runs a generated snapshot of the resolved Compose config so fixed host
ports cannot survive a multi-file merge. Literal dollar signs are escaped for
Compose's second interpolation pass. Resolved environment values can appear in
that snapshot, which is stored with mode `0600` in the private temporary instance
directory. The snapshot is never committed to the checkout.

Each Docker start removes previous containers and volumes and recreates them.
Seed or migrate fresh data at startup. Use project-owned volumes for mutable
data; do not bind-mount live databases or depend on persistent worktree data.
Stop and backend shutdown run `down -v --remove-orphans` for that project and
release its ports after successful cleanup. Logs remain in the temporary
instance directory. Failed cleanup keeps reservations and offers **Remove
containers**. Other worktrees keep running. Native instances retain their
existing temporary data and log behaviour.

Never commit secret values. If environment values are needed, reference an
untracked env file with `required: false`, add it to Git ignore rules and
supply values locally. This feature does not copy live data or task history.
`ORCH_DOCKER_BINARY` selects the CLI. Build, start and readiness timeouts are
separate: `ORCH_INSTANCE_BUILD_TIMEOUT=1200`,
`ORCH_INSTANCE_START_TIMEOUT=300`, `ORCH_INSTANCE_READY_TIMEOUT=300` (seconds).

### Merge a worktree into local main

Workspace details offers **Merge to main** beside the displayed source branch,
commit, and destination checkout path. The destination is the existing checkout
holding `refs/heads/main`, even when that is a linked worktree rather than the
primary folder. Local edits do not block this action and remain uncommitted; Git
refuses a merge that would overwrite them. When tracked or untracked changes exist,
an additional **Commit and merge** action is available. It commits all displayed non-ignored changes in each affected
checkout, including local main, then merges. A short-lived read-only agent generates
one commit subject per checkout; the service stages the captured content and creates
the commits. `commit_model` in the orchestrator config selects the model, defaulting
to `gpt-6-luna`. Changes are captured as Git trees using a temporary index, and
rechecked before acceptance and after message generation. New changes require a
fresh attempt. **Merge to main** remains available without committing local edits.
If Git reports conflicts, a short-lived `conflict-resolver` agent gets one attempt
to resolve them, using `gpt-6-luna` with low reasoning effort by default. The role
can be configured in `roles/conflict-resolver.toml`; a built-in default is used
when the target project has no such role. There is no automatic model or effort
escalation. The agent edits only conflict paths and reports whether all conflicts
are resolved. The service stops the agent, verifies checkout identities, index
ownership, edit scope and remaining conflict markers, then stages the resolution
and creates the merge commit. It does not run tests during resolution. Resolver
summaries and blockers appear in the saved operation's Git diagnostics.
Missing main, detached or changed branches, unfinished Git operations,
submodules, active execution, archive operations, and unresolved merges block
acceptance. Ignored files are protected against overwriting by Git.

This action merges the captured source commit with a fast-forward or normal merge
commit. It does not fetch, push, switch branches, squash, rebase, archive, or delete.
The existing diff/log views still compare against the recorded base; they are not
a preview against main. Both workspaces are temporarily reserved as `merging`.
Verified completion restores `active`, so the worktree can accept tasks and merge
new commits later. Outcomes are separate persisted records, not lifecycle statuses.

The eligibility GET returns `eligible`, visible `blockers`, `source_workspace_id`,
`source_branch`, `source_sha`, `destination_workspace_id`, `destination_path`,
`destination_sha`, and `latest_operation`, plus `can_commit`, `dirty_checkouts`, and
`changes` (workspace IDs mapped to captured Git tree SHAs). POST requires these six string
fields (the five captured identities plus a caller-generated operation ID):

```json
{
  "operation_id": "unique-client-operation-id",
  "source_branch": "feature/example",
  "source_sha": "full-source-commit-from-eligibility",
  "destination_workspace_id": "destination-id-from-eligibility",
  "destination_path": "/actual/main/checkout",
  "destination_sha": "full-main-commit-from-eligibility"
}
```

For **Commit and merge**, also send `"commit_changes": true` and `"changes"`
copied from eligibility. Both the captured HEADs and change trees must still match.
Operation `phase` is `committing` or `merge`; `commits` lists created commit SHAs,
messages, and checkout paths. A failed merge retains these commits. An interrupted
commit phase never resumes automatically: reconciliation verifies the captured
trees and recognized commits, retains the work, and asks for a fresh attempt.
Unexpected checkout states remain reserved for recovery. Migration 7 adds these
fields while preserving older merge records.

POST returns HTTP 202 with `operation` and `status_url`; acceptance is not success.
Reuse the same ID and exact request after a lost response. Different input for an
existing ID returns 409. Invalid requests return 400, missing resources 404, and
stale or unsafe requests 409 with an explanation. Status GET returns HTTP 200 for
an existing operation, including failed attempts. Inspect `operation.state`:
`accepted`, `running`, `merged`, `already_integrated`, `failed`, or
`recovery_required`. Success includes the destination path and `resulting_sha`;
failures include an error, bounded diagnostics, and captured conflict paths.

The browser saves the request per workspace before submitting and polls its saved
operation after reload. A lost response offers **Check saved merge attempt** before
retrying; it reuses that operation ID. A terminal failed attempt needs a new ID.
Accepted work belongs to the application and continues after a browser disconnect.
Service shutdown stops its managed Git process group and retains uncertain state.
Migration 5 adds merge records and indexes without replacing task/archive history.

A conflict the agent cannot resolve is aborted only when its MERGE_HEAD and
original HEAD match this operation and its edits stayed within the assigned
paths. Unexpected edits are retained for inspection. Cleanup must be verified
before releasing reservations. Timeouts,
interruption, or uncertain checkout state retain `merge_recovery_required` on both
workspaces. Startup and merge/status reads reconcile dead owners and verify the
original HEAD, exact fast-forward result, or two-parent merge result before
releasing them. A live or unverifiable orphan Git process group stays blocked.
The child waits for its persisted process identity before executing Git, so a crash
before recording that identity cannot start a merge.

For recovery, inspect the reported destination with `git status`, `git log`, and
`git reflog`. Stop any remaining merge process before editing Git state. Resolve or
abort an unfinished merge manually after checking its ownership, then reload to
reconcile. An unexpected HEAD or checkout identity remains blocked for operator
inspection; do not clear reservations just to retry. No destructive reset is run.
External Git tools do not honor orchestrator reservations, so avoid concurrent
manual Git changes in either checkout during a merge.

Manual acceptance (not performed during implementation):

0. Make separate tracked and untracked changes in the source and local main.
   Confirm **Merge to main** is available alongside optional **Commit and merge**
   and both file lists. Merge to main preserves local edits; Git rejects overwrites.
   Commit and merge creates one generated commit per checkout before merging.
   Reload during generation and confirm the same attempt continues. Change a file
   after capture and confirm the action stops rather than committing new content.
   With both checkouts clean, confirm only **Merge to main** is offered. Interrupt
   message generation or a commit and confirm changes/created commits are retained
   and the persisted attempt explains retry or recovery.

1. In a disposable repository, merge a clean branch that can fast-forward main.
   Check the displayed destination/SHA, unchanged source branch/files, restored
   `active` status, and ability to submit another task. Add another commit and merge
   again; the new attempt must capture the new source SHA.
2. Create independent, nonconflicting commits on main and a worktree. Merge and
   inspect the resulting two-parent commit. Merge again and expect “Already
   integrated into local main” with no extra commit.
3. Create compatible conflicting committed edits. Confirm one `conflict-resolver`
   agent runs at low effort, its diagnostics explain the resolution, both changes
   survive, and main has a clean two-parent merge commit. Repeat with an ambiguous
   conflict the agent reports as unresolved: verify main returns to its original
   clean HEAD without MERGE_HEAD. Interrupt resolution or introduce an unassigned
   edit and verify recovery reservations remain until operator inspection.
4. Add tracked, staged, and untracked changes to each checkout in turn. Verify
   specific blockers and preservation of files. Check that an ignored file which
   would be overwritten makes Git fail safely. Exercise an unfinished merge or
   rebase, detached source, missing main checkout, and changed source/destination
   SHAs between eligibility and POST; all must block safely.
5. Check out main in a linked worktree while the primary checkout holds another
   branch. Verify the displayed and actual destination is that linked checkout.
   Register a newly created source worktree and merge without restarting.
6. Race merge requests, task starts/continuations, and archive requests against both
   checkouts, including requests through two services sharing the same database.
   Only one unresolved repository merge may exist; reserved checkouts reject
   execution and deletion while unrelated workspaces remain usable. Repeat an ID
   with identical input and then different input; expect the same operation and
   a 409 respectively.
7. Disconnect after POST and reload during execution. Verify the saved ID is queried
   and no duplicate merge occurs. Stop/restart the service around acceptance,
   execution, and completion. Check verified outcomes or explicit recovery blockers;
   no hidden unfinished merge may be reported as success. After manually aborting
   an interrupted owned merge, reload and check reconciliation releases reservations.
8. Use the keyboard to reach and activate the button. Check visible focus, announced
   progress/results/errors, destination wrapping at narrow widths, and disabled
   merge/archive controls while busy. Switch workspaces during submission and
   polling; no previous workspace result or error may appear in the new page.

### Small tasks

The reviewer owns source approval in every implementation workflow, including
PR completion. It compares the complete diff with the request and all
supplied UX and architecture acceptance criteria. Required improvements go back
to the implementer, then directly to the reviewer. QA validates the approved
commit; UX and architecture specialists provide plans and advice.

`small-change` scope limits: one clear outcome, straightforward acceptance criteria,
a localized change using existing patterns, and a comfortably reviewable diff. More
than five implementation files requires an explanation, not an automatic stop.
Migrations, new background services or recovery systems, substantial contract or
architectural changes, and dependencies or design decisions that break those
conditions require escalation. Use `feature` or `feature-lite` for UI work that needs
a UX brief, and `feature` for backend work that needs an architecture plan.

The `ui-small`, `backend-feature`, `bugfix`, `review` and `research` workflows were
retired after the usage audit (`make workflow-audit`).

The matching implementer recipes are available in agent conversations. Recipes
provide guidance; independent reviews and revision limits belong to workflows.

All implementation workflows now defer tests, typecheck, and lint to final QA
following reviewer approval. QA uses repository-defined commands and avoids
combined-command duplication. Task and repository prohibitions take precedence;
policy skips and unavailable commands are reported separately from passes.
QA sends source and test failures to the implementer, including stale test doubles.
When a command also hits environment restrictions, QA reports the failures and
blockers separately so the implementer can still repair the failures. Each repair
is committed and reviewed against the original plans. Requested source changes
cycle through implementer and reviewer until approved, within the source revision
limit, before a fresh QA pass. Unclear decisions stop without requesting changes,
and a revision that returns the same rejected commit stops with the implementer
report instead of repeating reviews. A cycle allows up to
three repairs and stops earlier when the same failures persist across three QA
passes or a repair produces no new commit. For sandbox permission errors such as
local test-server socket binding, QA requests approval through its execution tool
and retries only the affected command once in the same checkout, after stopping
the earlier invocation. This recovery belongs to the current QA pass and does not
consume a source repair round. Task/repository restrictions and approval denials
still apply. QA records both invocations and sends any source/test failures to the
implementer. Missing dependencies, unavailable or denied approval, or a retry that
remains restricted block validation without auto-installing or changing sandbox
configuration or persistent permissions.
The task page shows why validation stopped, affected commands, repair counts,
and recovery actions. Resolve blockers or inspect persistent failures, then choose
Continue to authorize fresh QA and another bounded repair cycle. Previous reports
are retained. Provider CI and deployment checks remain separate gates.

Manual acceptance: submit a quick UX fix and confirm the brief reaches the
implementer and reviewer cycle until approval; UX is never an approval gate. Confirm a malformed reviewer decision and a revision with no new commit stop with a specific explanation. Confirm an older paused run at a removed review gate can Continue with its implementation intact, fresh reviewer approval, and an explicit 20-step extension when its budget is exhausted. Submit a backend-only task,
then one requiring UI edits, and inspect the disclosure. Exercise passing checks,
policy skips, missing tools, mixed failures and blockers, successful repairs, and
repeated failures. Confirm the task page explains each stop and how to continue,
stale commit results cannot publish, and only explicit Continue renews the repair budget. Browser
acceptance remains a separate manual step.

### Task attachments

The web composer accepts dropped files and images pasted into the message field.
On macOS, Control + Command + Shift + 4 copies a cropped screenshot for pasting.
Selected files are read into browser memory before upload requests, then stored
as managed attachments. If macOS denies access to a temporary screenshot, the
selection shows a read error; paste from the clipboard or select the saved PNG.
These changes affect the Orchestrator web composer, not the native Codex app.

For older messages containing escaped paragraph breaks, **Format escaped line
breaks** provides an optional display repair. **Show original text** restores the
original display; neither action rewrites saved messages. Check code snippets
against the original before copying, since the display repair expands escapes.

New Codex threads receive the service's configured API address and SQLite store
location for read-only inspection when a task link's frontend is unreachable.
Codex process output is drained into service logs, including MCP diagnostics;
an MCP handshake failure still needs its underlying server error diagnosed.

The web composer supports file selection and drag and drop for task creation,
agent follow-ups, and workflow question responses. Attachment-only requests are
allowed; questions still require answers and approvals still require a decision.
Files belong to the task and are shared with every agent role, including reviewers.

Uploads are gated until cleanup and agent-delivery source approval. After approval,
set `attachments_enabled = true` in the service's `config.toml`, run `make install`
to install Pillow, and restart the service. `GET /api/attachment-limits` reports
availability and limits. Defaults are 10 files per message, 20 MiB per file,
200 MiB per task, and 24 hours for abandoned upload drafts. Config fields are
`attachment_files_per_message`, `attachment_max_file_bytes`,
`attachment_max_task_bytes`, and `attachment_draft_hours`.

Managed bytes live under `data_dir/attachments`, outside checkouts and archives.
Completion and reversible task archiving retain them. Removing a worktree
permanently purges attachments of **all** its tasks, including archived tasks,
and unsubmitted workspace drafts. Failed deletion remains retryable even after
the checkout is gone. History retains file metadata; restoring history cannot
restore deleted files. Restart copies available files into independent ownership;
unavailable files require reselection or explicit omission.

PNG, JPEG and WebP still images are validated for preview and native image input.
Other files are downloadable resources for agent tools. Files are not extracted,
converted or executed automatically. Backend transcripts, user downloads, and
agent-created copies or derived outputs are outside managed deletion guarantees.

Feature workflows require [developer plan approval](docs/plan-approval.md) in the
web task page after UX and architecture planning. Discuss or edit the saved plan,
send feedback back to a planning agent, or approve the revision to start implementation.
