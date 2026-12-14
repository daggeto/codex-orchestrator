# Codex Orchestrator — Operations Guide

## Quick Start

```bash
cd codex-orchestrator
source .venv/bin/activate

# Start daemon with a team
orch start --spawn-team architect --spawn-team implementer --spawn-team reviewer

# Or spawn individually
orch agent spawn architect
orch agent spawn implementer
```

## Architecture

```
┌──────────────────────────────────────────────────────────┐
│                     HTTP API (:8420)                      │
│  /api/agents  /api/send  /api/skills  /api/hitl  /events │
└────────────────────────┬─────────────────────────────────┘
                         │
┌────────────────────────▼─────────────────────────────────┐
│                    Orchestrator                           │
│  ┌──────────┐ ┌──────────┐ ┌─────┐ ┌──────┐ ┌────────┐ │
│  │ Registry │ │Supervisor│ │HITL │ │Skills│ │Handoff │ │
│  └────┬─────┘ └──────────┘ └─────┘ └──────┘ └────────┘ │
│       │                                                  │
│  ┌────▼─────────────────────────────────────────┐        │
│  │              Agent Registry                   │        │
│  │  ┌─────────┐  ┌─────────┐  ┌─────────┐      │        │
│  │  │ Codex   │  │ Codex   │  │ Claude  │      │        │
│  │  │ :9001   │  │ :9002   │  │ (proc)  │      │        │
│  │  │architect│  │implement│  │ planner │      │        │
│  │  └─────────┘  └─────────┘  └─────────┘      │        │
│  └──────────────────────────────────────────────┘        │
│                         │                                │
│  ┌─────────┐  ┌────────▼┐  ┌──────────┐                │
│  │EventBus │  │SQLite DB│  │Workflows │                │
│  └─────────┘  └─────────┘  └──────────┘                │
└──────────────────────────────────────────────────────────┘
```

## Roles

| Role | Backend | Model | Purpose |
|------|---------|-------|---------|
| architect | codex | gpt-5.4 | Design, plan, review architecture |
| implementer | codex | gpt-5.1-codex | Write code, run commands |
| reviewer | codex | gpt-5.4 | Code review (read-only) |
| qa | codex | gpt-5.4 | Test execution, verification |
| planner | claude | opus | Task decomposition, strategy |

Roles are defined in `roles/*.toml`. Edit model, sandbox, approval_policy freely.

The `dev-environment` profile runs the Docker setup side chat with Claude and
read-only Read/Grep/Glob tools. It proposes files under `.orch/dev/` for the user
to apply and appears through the normal Agents profile loader. It is not a
workflow node and does not change existing workflow roles.

## Sending Messages

```bash
# Simple send
orch send architect "Design an auth system for this project" --cwd /path/to/repo

# Supervised send (enforces deliverables, rejects noise)
orch supervised-send implementer "Add a /health endpoint" --cwd /path/to/repo
```

### Supervised vs Unsupervised

**Unsupervised** (`orch send`): raw agent response, no quality gate.

**Supervised** (`orch supervised-send`): the supervisor checks for:
- Deliverables (commits, file changes, test results, review decisions)
- Noise ratio (rejects if >50% acknowledgement filler)
- Role-specific requirements (implementer must change files, reviewer must decide)
- Auto-retries with direct correction if agent blabs

## Skills

Skills are reusable prompt templates with verification criteria.

```bash
# List skills
orch skill list
orch skill list --role implementer

# Run a skill
orch skill run code-review reviewer -v diff="$(git diff)" --cwd /path/to/repo
orch skill run investigate-bug architect -v bug_description="Login fails on Safari" --cwd /repo
orch skill run decompose-task planner -v task="Build user dashboard"
```

Add custom skills as TOML files in `skills/`:

```toml
[skill]
name = "my-skill"
description = "What it does"
roles = ["implementer", "architect"]
prompt_template = "Do {thing} in {cwd}..."

[skill.input_schema]
thing = "What to do"
cwd = "Working directory"

output_expectations = ["file changes", "test results"]
verification = ["Tests pass", "Files committed"]
```

## Workflows

Built-in workflows orchestrate multi-agent pipelines:

```bash
# List workflows
orch workflow list

# Run feature pipeline: architect → implementer → reviewer (with revision loop)
orch workflow run feature -v task_description="Add OAuth login" --cwd /path/to/repo

# Bug investigation → fix → QA verification
orch workflow run bugfix -v task_description="Login timeout on slow networks" --cwd /repo

# Parallel research by multiple agents
orch workflow run research -v task_description="Evaluate switching from REST to gRPC"
```

`feature-designed` runs Claude Design before the feature stages. It starts from a
design brief folder prepared on the workspace's Design brief page, runs
`claude "/design ..."` in an embedded terminal tab, and waits for you to approve
the screens. See [docs/design-files.md](docs/design-files.md#or-let-a-task-run-claude-design).

## HTTP API

When running with `orch start`, the API is available at `http://127.0.0.1:8420`.

### Key Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | /health | Orchestrator health |
| GET | /api/agents | List all agents |
| POST | /api/agents | Spawn agent `{"role": "architect"}` |
| POST | /api/send/{role} | Send message `{"message": "...", "cwd": "..."}` |
| POST | /api/supervised/{role} | Supervised send |
| GET | /api/skills | List skills |
| POST | /api/skills/{name}/run | Run skill |
| POST | /api/workflows/{name}/run | Run workflow |
| POST | /api/workspaces/{id}/design-folder | Prepare `design/<slug>/` for Claude Design `{"name": "...", "slug": "...", "body": "..."}` |
| GET | /api/workspaces/{id}/design-files?stage=brief | Design folders prepared for Claude Design |
| GET | /api/tasks/{id}/design-files/{path} | A file from the task's Claude Design folder, served sandboxed |
| GET | /api/hitl/pending | Pending approvals/escalations |
| POST | /api/hitl/approvals/{id} | Resolve approval |
| GET | /api/events?pattern=* | SSE event stream |

### Checkout test environments

| Method | Endpoint | Purpose |
|---|---|---|
| GET / POST / DELETE | `/api/workspaces/{id}/instance` | Describe, start or stop a checkout instance. GET `?refresh=1` schedules Docker discovery and setup validation. |
| GET / PUT | `/api/workspaces/{id}/dev-setup` | List setup files or apply a complete file proposal. |
| GET / PUT | `/api/workspaces/{id}/dev-setup/files/{path}` | Read or save one setup file. |
| POST | `/api/workspaces/{id}/dev-setup/chat` | Read-only infra chat; `include_log: true` attaches the latest instance log tail. |

Setup file and chat routes require an active worktree. Paths are relative to
`.orch/dev/`, at most three levels deep, with no traversal or escaping symlinks.
Limits are 40 files, 256000 bytes per file and 1000000 bytes total. Saves retain
invalid Compose text and return validation errors for editing. Apply validates
all paths and sizes before writing any file. Chat proposals are validated
without writing to the checkout.

Other repositories use `.orch/dev/compose.yaml`; Orchestrator worktrees keep the
native Python/Vite runner. Docker Desktop, OrbStack or Colima and the Compose
plugin are required. Use repository-root build context `../..` and a Dockerfile
path such as `.orch/dev/Dockerfile`. Servers bind `0.0.0.0` in containers. Orch
ignores fixed host ports and reserves a distinct loopback port per published TCP
container port. Set `orch.open: "true"` to choose the primary service (otherwise
first by name), and `orch.health` for readiness (default `/`). Do not use
`container_name`, host networking or external resources. Named volumes and
networks are scoped to the instance project. Open test app opens the primary
service root; the health path is only probed for readiness. Successful one-off
migration/seed jobs may exit with code 0. Published services must remain running.
The generated resolved Compose snapshot escapes literal dollars and is private
(mode `0600`) because it can contain resolved environment values.

Each start removes old containers and volumes. Seed fresh data on startup and
avoid persistent host data mounts. Stop and shutdown remove the project's
containers and volumes, then free its ports. A cleanup failure retains the
reservations until removal succeeds. Keep secrets in a Git-ignored env file,
referenced with `required: false`; never commit values. See README's Test
instances section for the editor and agent flow.

### SSE Events

Connect to `/api/events` for real-time events:

```bash
curl -N http://127.0.0.1:8420/api/events?pattern=*
```

Topics: `agent.*`, `workflow.*`, `supervision.*`, `hitl.*`, `work.*`

### Embedded terminal

Use **Open terminal** on a workspace page (main checkout or worktree) or a task
page. It opens a shell tab in that checkout in the panel on the right. Tabs are
saved in the browser. Closing a tab only detaches it, and the shell keeps
running. Reopen it from the history button or with Ctrl+Shift+T. The skull button
kills the tab's shell and every process running in it.

Install tmux (`brew install tmux`) so shells also survive backend restarts.
Without tmux, shells live as long as the backend. Set `ORCH_TERMINAL_TMUX=0` to
skip tmux.

| Method | Path | Description |
|--------|------|-------------|
| GET | /api/terminal/ws?workspace={id}&session={id} | PTY WebSocket. Binary frames carry input and output. JSON `{"type":"resize","cols":..,"rows":..}` resizes the PTY |
| GET | /api/terminal/sessions | Running sessions |
| GET | /api/terminal/sessions/{id}/output?lines=200 | Recent plain-text output, for parsing results |
| DELETE | /api/terminal/sessions/{id} | Kill the session and all its processes |

The server resolves the workspace id to a checkout itself and checks it against
`git worktree list`. The WebSocket also requires a local Host and a trusted
browser Origin. In Python, `app['terminals'].add_listener(fn)` taps raw output
from every session. Workflow steps share the same manager through
`orch.terminals`: the Claude Design step starts its session there, so it shows up
as a tab the user can open from the task page.

## Supervision Protocol

The supervisor enforces productive agent behavior:

1. **Deliverable detection** — extracts commits, test results, file changes, review decisions from responses
2. **Noise detection** — flags acknowledgements, narration, and filler
3. **Role-specific requirements** — implementer must produce code, reviewer must decide
4. **Auto-correction** — if agent blabs, sends direct correction and retries
5. **Verification** — file changes from the server are trusted; text claims are not

### What gets rejected

- "I'll analyze the codebase and..." (narration without action)
- "Understood, I'll proceed with..." (acknowledgement without deliverable)
- Reviewer response without APPROVED/CHANGES_REQUESTED
- Implementer response without file changes

## HITL (Human-in-the-Loop)

### Approval Gates

Workflows can pause for human approval:

```bash
# Check pending
curl http://127.0.0.1:8420/api/hitl/pending

# Approve
curl -X POST http://127.0.0.1:8420/api/hitl/approvals/abc123 \
  -d '{"status": "approved", "response": "looks good"}'

# Reject
curl -X POST http://127.0.0.1:8420/api/hitl/approvals/abc123 \
  -d '{"status": "rejected", "response": "need tests first"}'
```

### Auto-approval Rules

```python
from orchestrator.hitl import AutoApprovalRule

orch.hitl.add_auto_rule(AutoApprovalRule(
    name="low-risk-auto",
    risk_levels=["low"],
    roles=["architect"],  # auto-approve architect's low-risk actions
))
```

## Configuration

### Orchestrator config (`~/.codex-orchestrator/config.toml`)

```toml
data_dir = "~/.codex-orchestrator"
base_port = 9001
max_agents = 20
api_host = "127.0.0.1"
api_port = 8420
health_check_interval = 10.0
default_model = "gpt-5.4"
```

### Test instance environment variables

| Variable | Default | Purpose |
|---|---|---|
| `ORCH_DOCKER_BINARY` | Docker on PATH or common install paths | Select the Docker CLI. |
| `ORCH_INSTANCE_BUILD_TIMEOUT` | `1200` seconds | Docker image build deadline. |
| `ORCH_INSTANCE_START_TIMEOUT` | `300` seconds | Compose up deadline. |
| `ORCH_INSTANCE_READY_TIMEOUT` | `300` seconds | Primary HTTP service readiness deadline. |
| `ORCH_NODE_BINARY` | PATH/nvm discovery | Native Orchestrator Vite Node candidate. |

### Role config (`roles/architect.toml`)

```toml
[role]
name = "architect"
backend = "codex"           # or "claude"
model = "gpt-5.4"
sandbox = "read-only"       # read-only | workspace-write | danger-full-access
approval_policy = "on-failure"  # untrusted | on-failure | on-request | never
max_threads = 5
max_turn_seconds = 300
system_prompt = "..."       # appended to the strict role template
tags = ["planning"]

[role.features]
# codex feature flags

[role.config]
# codex config overrides
```

## File Structure

```
codex-orchestrator/
├── src/orchestrator/
│   ├── core.py          # Main orchestrator
│   ├── config.py        # Configuration
│   ├── supervision.py   # Noise detection, deliverable verification
│   ├── hitl.py          # Human-in-the-loop gates
│   ├── skills.py        # Skill registry and execution
│   ├── handoff.py       # Context transfer between agents
│   ├── prompts.py       # Strict role prompt templates
│   ├── agents/
│   │   ├── base.py      # Abstract agent interface
│   │   ├── codex.py     # Codex WebSocket agent
│   │   ├── claude.py    # Claude subprocess agent
│   │   └── registry.py  # Lifecycle, health, ports
│   ├── protocol/
│   │   ├── jsonrpc.py   # JSON-RPC types
│   │   └── events.py    # Stream event types
│   ├── workflows/
│   │   ├── engine.py    # DAG execution
│   │   ├── steps.py     # Step types (Assign, Review, Gate, Parallel)
│   │   └── builtins.py  # Feature, bugfix, review, research workflows
│   ├── state/
│   │   └── store.py     # SQLite persistence
│   ├── events/
│   │   └── bus.py       # Pub/sub event bus
│   └── api/
│       └── server.py    # HTTP + SSE API
├── roles/               # Role TOML configs
├── skills/              # Skill TOML configs
├── workflows/           # Custom workflow configs
└── .venv/               # Python virtual environment
```

## Working with task files

After source approval, enable `attachments_enabled = true` in `config.toml` and
restart the service. The source gate keeps uploads unavailable until cleanup and
shared agent delivery have been reviewed. Install the updated Python dependencies
with `make install` before enabling it.

Use **Attach files** or drop files into the attachment area on the task composer,
agent follow-up composer, or workflow response form. Both paths use the same upload
pipeline. Each row shows its name, size and state. Sending waits until every selected
file is ready. Failed uploads keep the text and successful selections. Retry the
file or remove it; an oversized file needs a smaller replacement. A request can
contain files without text, but workflow answers and approval decisions remain
required. General workflow chat is not an attachment destination.

Ready uploads recover after reload. Browser file selections do not: interrupted
uploads may need **Recover uploaded files**, or removal and reselection from your
device. If the request was accepted before its response was lost, recovery offers
**Open accepted task** using the files' saved ownership. This opens the original
task even when execution settings reset after reload; the files cannot be submitted
again. If file recovery fails, sending and file edits stay blocked until
**Retry file recovery** confirms their state. Otherwise, retry an uncertain
submission without changing its contents. Workflow retries retain the original
submission workspace even after execution moves into an isolated worktree.
Completed selections expire if abandoned for 24 hours.

Task files appear above the participant history, with references beside their
originating messages. Every role resolves the same task context on each turn.
Codex uses native `localImage` blocks and checks model image capability; Claude uses
stream-json user content over stdin and requires a compatible CLI and image-capable
model. [Claude's streaming input documentation](https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode)
describes the image block contract. Actual readability and image inspection with
each configured backend remain a separate QA gate. Generic files are resources for
tools, not a promise of document conversion.

Defaults: 10 files per message, 20 MiB per file, 200 MiB per task. Previewable images
must be still PNG, JPEG or WebP with at most 25 megapixels. Files are private under
`data_dir/attachments`; configure `data_dir` outside all registered Git checkouts.
No attachment is automatically copied into a checkout or archive.

Completing or archiving a task retains its files. Continuing keeps the same task
ownership. Restarting creates independent copies of available files; deleted files
require reselection in a new task, or an explicit choice to omit them. After checkout
removal, Restart uses the repository's active Main workspace with normal task
isolation. The restart form shows the destination and retains the request.
Removing a worktree cancels unfinished tasks, verifies and removes its checkout, then purges
managed files for every task currently owned by that worktree and its unbound drafts.
Deletion failure stays visible and retryable. Restoring a task restores history only.
Agent-created copies, provider transcripts and downloaded files are not managed
attachment content and are outside this deletion guarantee.

QA after source approvals: use `make test-python`, `make test`, `make typecheck`, and
`make build`. Browser acceptance is separate: picker/drop parity, keyboard operation,
focus after removal, screen-reader status announcements, narrow layouts, long names,
large images, upload recovery, deleted-file visibility, and cleanup failure/retry.
Verify actual file reading and image inspection with every configured backend and
role, including reviewers and continued workflows, before enabling uploads for use.
