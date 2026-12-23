"""Single catalog for Make targets, execution, summaries, and detailed help.

Keep this catalog aligned with cli.py and web/package.json. No project
dependencies are needed to read help; execution forwards arguments as argv.
"""

from __future__ import annotations

import os
from pathlib import Path
import shlex
import subprocess
import sys
from dataclasses import dataclass


ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Command:
    name: str
    summary: str
    backend: str
    argv: tuple[str, ...]
    details: str
    examples: tuple[str, ...]
    # Run restart_gate.py (lint-python, then smoke) before the command itself.
    startup_checks: bool = False


COMMANDS = (
    Command("start", "Start the orchestrator service without prompts.", "orch", ("start",),
            "First runs the startup checks (make lint-python, then make smoke) with this checkout's .venv; "
            "a failure prints the failing output and nothing starts. Set ORCH_SKIP_CHECKS=1 to start anyway. "
            "Then starts using configuration and supplied options. "
            "Roles are loaded from --roles-dir or configured roles_dir (global roles/ by default), "
            "with target-project roles/ loaded as well. "
            "Role files seed agent profiles in the database; profiles edited on the web Agents page keep their edits when files change. "
            "Workflows built on the web Workflows page are compiled at startup alongside the built-ins. "
            "When an agent in a workflow step hits a provider usage or rate limit, the step retries once on a fallback model. "
            "Each agent profile sets its fallback (automatic switch to the other provider, a custom provider and model, or off; role files use a fallback table), "
            "and each workflow node uses its agent's fallback unless it sets its own or turns it off. "
            "When the fallback is also limited or turned off, the run pauses instead of failing: the task shows when the limit resets, "
            "and the service continues the run from that step at that time (Continue retries sooner). Limit cooldowns survive restarts. "
            "A graph node that returns the same blocked result twice on the same commit asks you to retry, give guidance, or stop. "
            "Blocked automated checks first get one implementer environment-preparation turn, then ask you. "
            "A graph reviewer that requests changes three times (max_rounds on the review edge changes it), returns the same blocking findings three times in a row, "
            "or reports REVISION_CHURN asks you to allow more rounds with optional guidance, accept the work as it is, or stop. "
            "A failed task that hit the UX gate now shows the scope options, and Continue in feature passes the original prompt, the saved analysis and the source worktree's commits to the new task. "
            "Final validation reruns failing checks on the task's base commit in a disposable checkout and fails the task only on new failures; "
            "failures that also fail there are listed as pre-existing on the task page (graph checks nodes compare the same way and report new_failures and pre_existing). "
            "A step that fails with the same error on the same commit, or checks that fail the same way after a repair, are not retried: the task asks you to retry, give guidance, or stop. "
            "A scope escalation from the implementer or a validation repair does not fail the task. It waits as Needs a scope decision with three choices: fix it in this task, "
            "split it into a new task (started from repository Main), or accept and continue with the current scope. "
            "Workspace merge details list every blocker in plain language. Leftover Git state with no operation running (a stale AUTO_MERGE, a merge autostash, or an old index.lock) "
            "gets a Clean up button that asks for confirmation first. "
            "Reviewers and QA report each issue with file and line, root cause, whether the task caused it or it already existed on the base commit, and a concrete fix or the decision you must make; "
            "blocking graph findings without cause, origin and fix are sent back for a corrected result. "
            "Runs until Ctrl+C, which stops the service and its agents. "
            "Use --cwd for the target project, --roles-dir for separate role definitions, "
            "--api-port to change the port, --no-api to disable HTTP, and repeat --spawn-team for initial agents. "
            "The API port defaults to 8420. The task home registers server projects persistently, "
            "accepts durable tasks asynchronously, and starts a task-owned team. "
            "Browser disconnects leave accepted work running; service shutdown interrupts it. "
            "Workspace details can merge a captured worktree commit into the checkout holding local main. "
            "The top-right menu holds backend Stop/Start and Restart, the theme toggle, and, on a worktree or its task page, Open worktree in iTerm2 (macOS only; macOS may ask to allow automation the first time). "
            "Start test instance builds the active worktree's .orch/dev/compose.yaml with Docker Desktop, OrbStack or Colima and the Compose plugin, "
            "including Orchestrator worktrees, so no host-side dependency install is needed. "
            "The header Assistant (⌘J) offers Set up Docker through the read-only dev-environment agent; it proposes files for explicit Apply. After a failed instance, Ask the agent to fix attaches the log. Edit Docker setup opens the checkout-local file editor. "
            "Use build context ../.. and Dockerfiles under .orch/dev; published TCP container ports each get a reserved host port on 127.0.0.1. Fixed host ports are ignored. "
            "Use orch.open=true to choose the primary service and orch.health for its readiness path (default /); omit container_name and external volumes/networks. "
            "Every Docker start removes old containers and volumes, then builds fresh ones; Stop and server shutdown run down -v --remove-orphans and free reserved ports after successful cleanup. "
            "Keep secret values in an untracked env file with required:false. ORCH_DOCKER_BINARY selects the Docker CLI. "
            "ORCH_INSTANCE_BUILD_TIMEOUT (1200 seconds), ORCH_INSTANCE_START_TIMEOUT (300) and ORCH_INSTANCE_READY_TIMEOUT (300) bound build, start and readiness separately. "
            "Open test app opens the primary service URL. Stop the instance before removing its worktree. "
            "Local edits do not block Merge to main and remain uncommitted; Git rejects overwrites. The optional Commit and merge action generates messages using the configured commit_model "
            "(gpt-6-luna by default), commits captured tracked/untracked changes in both checkouts, then merges locally. "
            "Conflicts get up to three progressing recovery attempts within ten minutes (conflict-resolver uses gpt-6-luna, low effort by default); "
            "the resolver retains task ownership but reads the captured Git conflicts without loading task attachments while the workspaces are reserved. "
            "missing capabilities can be installed in an isolated incident directory within that same budget. Task and merge pages retain attempt reports. "
            "The service verifies the edits and creates the merge commit. Unresolved conflicts are aborted safely; "
            "interrupted or unexpected edits retain recovery reservations. No automatic model escalation occurs. "
            "Merge operations persist across reloads, reserve both checkouts against tasks/deletion, "
            "and restore active status after verified completion; uncertain recovery remains blocked. No remote publication occurs. "
            "Codex backends require lsof and reserve ports across processes using shared per-user locks. "
            "Codex process output, including MCP startup diagnostics, is drained into service logs. "
            "New Codex threads receive the configured API address and read-only store location; shared prompts require real Markdown line breaks and file discovery before reads.",
            ("make start",
             'make start ARGS="--cwd /path/to/repo --roles-dir ./roles --spawn-team architect"',
             "ORCH_SKIP_CHECKS=1 make start"), startup_checks=True),
    Command("stop", "Stop this checkout's API and web services.", "python", ("scripts/stop_services.py",),
            "Finds listeners on API port 8420, Vite dev port 5173, and preview port 4173. "
            "Verifies each process command and working directory belong to this checkout before sending Ctrl+C (SIGINT). "
            "Before stopping the API it drains: new tasks, messages and continuations are refused, running workflow steps and chat turns finish, "
            "and workflows pause before their next step. It lists what it waits for and waits up to 15 minutes (--drain-timeout seconds). "
            "Paused tasks show as interrupted ('Paused for a service restart') and resume from the next step with Continue; "
            "steps waiting for your answer do not block the drain and ask again after the restart. "
            "If work is still running at the timeout, the drain ends, the service keeps running and nothing is stopped; Ctrl+C while waiting does the same. "
            "--now skips the drain and interrupts active tasks immediately, as before. "
            "Works after a service terminal closes. Waits up to 30 seconds for processes to exit, without force killing. "
            "Already stopped services are a no-op. "
            "Requires lsof and ps. Use --api-port, --web-port, or --preview-port for custom ports, "
            "and --timeout for a different shutdown wait in seconds. Services using --no-api cannot be discovered by port.",
            ("make stop", "make stop ARGS='--now'", "make stop ARGS='--drain-timeout 1800'",
             'make stop ARGS="--api-port 8421 --web-port 5174"')),
    Command("task", "Submit a task to the running service without prompts.", "orch", ("task",),
            "Default workflows are saved graphs seeded once. Their step structure and fixed settings are kept; description and step limit are editable on the Workflows page. Deletion is permanent; the task default small-change returns Unknown workflow until that name is recreated. Requires a quoted DESCRIPTION inside ARGS. Connects to the service started by make start; "
            "starts task-owned workflow agents, waits for the result, and prints the run ID. "
            "Uses the service's project directory unless --cwd is supplied. --workflow selects a workflow "
            "(small-change by default); --api-url selects another service port. Repeat --var/-v KEY=VALUE for inputs. "
            "feature-lite is an editable saved graph: UX and architecture MVP planning, developer plan approval (requested changes return to the architect), one implementation, one advisory source review, then a manual acceptance step in the task page. Advisory findings never trigger automatic repairs; at acceptance, Approve finishes or Request changes sends fixes to the implementer. No QA, automated checks, publication or CI stages run, and the advisory review does not imply source approval. "
            "design-system is a saved graph that creates or changes the repository design system in design-system/ (rules, tokens.json and component guidelines in the Claude Design export layout). Start the prompt with the mode: (Mode: extract) documents what the code already uses, (Mode: scratch) defines a new visual language, (Mode: update) applies a change request. It proposes a direction and asks questions at a direction approval step (answers and live chat keep approval pending; Request changes reruns direction planning), builds the folder in a worktree, runs one advisory UX review and waits for acceptance. It edits only design-system/, never app code, and never publishes; merge the worktree to adopt it. The repository's Design system page starts these tasks and previews unmerged versions. "
            "feature and feature-lite accept -v design_file=/absolute/path/repo/design/<slug>: a design folder (design.json, BRIEF.md, tokens.json, screens/*.html) written by Claude Desktop from a brief made on the workspace's Design brief page. The UX agent reads it as direction, maps every element and token to the project's own components and tokens, and hands the architect a design spec in codebase terms; agents never copy the design's markup or styles. Without it the UX agent designs the experience itself. "
            "feature-designed is a saved graph that runs Claude Design first. It needs -v design_file=/absolute/path/repo/design/<slug> pointing at a folder prepared on the Design brief page (BRIEF.md, CONTRACT.md, INSTRUCTIONS.md). It starts an interactive claude '/design ...' session with --permission-mode acceptEdits and --disallowedTools Bash in that folder's checkout, as a terminal tab you can watch and type into, and waits until design.json is valid, canvas-url.txt exists and the session is quiet (60 minute default; -v claude_design_timeout_minutes=N changes it, -v claude_design_launch=desktop skips the terminal and only watches the folder). A Design Approval step shows the screens; Request changes sends your text into the same Claude session, and Approve hands the folder to the feature stages as design_file. Plan approval then passes on its own, with the reason recorded, when the approved folder is unchanged and the plan reports design_changes: none. Local only; never publishes. "
            "small-change uses implementer and reviewer at medium effort, read-only UX applicability before edits, combined source review, and one fix round. When the review still requests changes after the fix, the task asks you: continue for one more fix, write guidance, approve as it is, or stop. Every graph workflow does the same unless a review edge sets its own max_rounds. The review of a small, low-risk change is skipped: at most 3 files and 50 changed lines, no deleted or binary files, and nothing that looks like auth, secrets, data, dependencies or deployment. A skip is recorded on the task, work that comes back is reviewed, always_review on a graph node turns skipping off, and pr-completion always reviews. After three consecutive rounds where each fix introduces a new blocking finding in the same code area, the reviewer marks the churn and the task stops early for a design decision. "
            "Small tasks have one clear outcome, straightforward acceptance criteria, a localized change using existing patterns and contracts, "
            "and a comfortably reviewable diff. Above five implementation files, explain why it remains small; file count alone does not stop work. "
            "Migrations, new background services or recovery systems, substantial contract or architectural changes, "
            "or dependencies or design decisions that break those conditions require escalation, which asks you to fix it in this task, split it into a new task, or accept and continue. "
            "Scope escalation or unresolved review stops with a saved report for an explicit follow-up task; it never publishes. "
            "Existing worktrees are reused without switching branches; Main tasks create one when isolation is needed. New task branches and checkout folders use task words plus a unique suffix; continuation retains their identity. "
            "All workflow roles share the resolved checkout and a workspace lease. "
            "Continuing a stopped workflow retains task-owned agents and the workspace lease, and updates the task when execution ends. "
            "Saved runs predating reviewer-only approval retain their workspace, implementation, plans, and budget; continuation obtains fresh reviewer approval before completion or publication. "
            "Continuing final validation retains prior setup and QA diagnoses for reassessment, authorizes fresh QA and up to three repair rounds with source review; failures that also fail on the base commit are pre-existing and do not block, and a repair that leaves the same failures asks you before another one. QA may request scoped execution approval and retry a sandbox-restricted command once per pass without consuming a repair round, subject to task/repository restrictions and approval decisions. Attempt- and commit-bound evidence is retained. Task pages show unresolved environment blockers, stopped repairs, and recovery actions. "
            "Before each QA pass the implementer prepares declared dependencies and source resolution in checkout-local ignored environments, preserving source and existing edits, and supplies QA tool paths. Dependency/import-path-only blockers permit one setup repair and fresh QA per cycle without a source commit. Setup or QA reports requiring in-scope source, manifest or lockfile changes enter the existing three-round repair budget with a committed repair and fresh source approval before preparation and QA resume; external or persistent setup blockers stop with recovery guidance. Installation and check restrictions still apply. "
            "Continuation atomically queues its unarchived task, preventing archive until execution ends. "
            "Legacy workflow runs without an owning task must restart as workspace tasks. "
            "Checkouts reserved for a local-main merge or merge recovery reject task execution. "
            "Feature includes UX and technical planning followed by mandatory developer plan approval in the web task page. "
            "Feedback planning, backend architecture and bug investigation require saved read-only roles before applicability assessment. Startup recovery reserves the stopped task and run before assessment or retained-commit review; it does not replay interrupted mutations. "
            "In saved graph workflows, agents whose result a person reviews also return a plain-language summary that the approval shows first; the full result passes unchanged to later nodes and implementers. "
            "Plans show short section summaries with expandable details; approval passes the complete saved plan to implementers. "
            "The readable plan remains available if preparation fails; feedback can return it to planning. Explicitly rejected plan actions show their error and permit correction or retry; uncertain transport outcomes retain the saved request for reconciliation. "
            "Planning accepts existing uncommitted edits and binds approval to checkout contents. Implementation handoff, source review, and specialist consultation bind to the task commit, preserve unrelated working edits, and inspect committed content; final QA runs on the selected checkout including local edits, and publication pushes only approved commits. Existing local edits do not block workflow stages. "
            "Changed checkouts receive a bounded workflow-assistant assessment before approval: compatible plans continue, while required technical replanning returns to developer approval. Eligible failures receive up to three actions within ten minutes: diagnosis, assigned source repair with fresh reviewer approval, isolated capability installation, a read-only retry, or a recapture that runs the capture step again on the same commit. A review that blocked on a capture's screenshots is never retried or re-reviewed on the same screenshots: recovery recaptures instead, once more than the graph's own two recaptures per commit, and then asks the developer. Playwright and Chromium are installed by the service itself, never by an isolated recovery install. Timed-out Codex turns wait up to 30 seconds for interruption to finish before the agent is stopped. Late checkout changes trigger one fresh recovery assessment within the original time/action budget; continued edits stop recovery. Uncertain side effects require explicit action. Existing blocked tasks receive serial startup recovery, and dashboard Retry recovery starts a new idempotent cycle without extending workflow budgets or bypassing approval. "
            "Waiting tasks remain visible in the sidebar. Revisions return directly to code review; "
            "material decisions can request specialist consultation, and substantial UI work can receive a final advisory UX report. "
            "Source inspection leaves visual/usability validation outstanding. "
            "feature is an editable graph that stays local; its Automated Checks step first installs missing declared dependencies into checkout-local .venv and node_modules, then runs the checks. Final UX findings are advisory follow-up work. pr-completion includes publication. "
            "Ctrl+C closes the client while submitted work remains running. Failed tasks return a nonzero exit status. "
            "This command does not start or stop an orchestrator service.",
            ("""make task ARGS='"Add search to the transactions page"'""",
             """make task ARGS='"Fix the empty state copy" --workflow small-change --api-url http://127.0.0.1:8421'""",
             """make task ARGS='"Prototype a saved filter" --workflow feature-lite'""",
             """make task ARGS='"Add OAuth login" --workflow feature'""",
             """make task ARGS='"Build the home dashboard" --workflow feature -v design_file=/Users/me/project/design/home-dashboard'""",
             """make task ARGS='"Build the home dashboard" --workflow feature-designed -v design_file=/Users/me/project/design/home-dashboard'""",
             """make task ARGS='"Design system from scratch (Mode: scratch)" --workflow design-system'""")),
    Command("roles", "List available role definitions and models.", "orch", ("roles",),
            "Reads role definitions from the configured roles directory and project roles directory. "
            "It shows the files only; the running service uses database agent profiles seeded from them, including web edits.",
            ("make roles",)),
    Command("status", "Show saved agents, threads, and work-item counts.", "orch", ("status",),
            "Reads persisted status and prints the data directory. Saved running status is not a process health check.",
            ("make status",)),
    Command("team", "Spawn a team using the supplied role names.", "orch", ("team",),
            "Pass space-separated roles, or omit them to use configured defaults. This CLI invocation stops "
            "its orchestrator on completion; use start --spawn-team for a long-running team. "
            "Workflows discover their teams automatically: small-change uses implementer, reviewer and QA; feature uses UX designer, architect, implementer, reviewer and QA.",
            ('make team ARGS="senior-ux-designer architect implementer reviewer"',)),
    Command("send", "Send a message to an agent by role.", "orch", ("send",),
            "Requires ROLE MESSAGE. Starts a saved non-task agent for the role on demand inside a leased task in a Git checkout; unavailable workspaces reject execution. Interrupted turns can continue from their task page using the saved session. Task-owned agents use task messaging. Quote the message inside ARGS to preserve it as one argument. "
            "Use --cwd to set the agent working directory. The implementer must use a separate task worktree "
            "unless the message explicitly requests main-branch implementation.",
            ("""make send ARGS='architect "Design an auth system" --cwd /path/to/repo'""",)),
    Command("supervised-send", "Send a role message with deliverable supervision.", "orch", ("supervised-send",),
            "Requires ROLE MESSAGE and accepts --cwd. Starts a saved non-task role agent on demand inside a leased task in a Git checkout. Reports accepted output or supervision issues, "
            "then lists detected deliverables and whether they were verified. The implementer must use "
            "a separate task worktree unless the message explicitly requests main-branch implementation.",
            ("""make supervised-send ARGS='implementer "Fix the user-list query" --cwd /path/to/repo'""",)),
    Command("agent-spawn", "Spawn one agent with a role and optional ID.", "orch", ("agent", "spawn"),
            "Requires ROLE and accepts --id. This invocation shuts down its orchestrator afterward; "
            "use start --spawn-team for persistent agents.",
            ('make agent-spawn ARGS="architect --id design-agent"',)),
    Command("agent-list", "List saved agent IDs, roles, backends, and status.", "orch", ("agent", "list"),
            "Reads agent records from the configured store without starting agents.",
            ("make agent-list",)),
    Command("agent-send", "Send a message to a specific agent ID.", "orch", ("agent", "send"),
            "Requires AGENT_ID MESSAGE. Starts the selected saved non-task agent on demand inside a leased task in a Git checkout. Records task participation and retains continuation settings after interruption. Use --thread/-t to resume a thread and --cwd to set its working directory.",
            ("""make agent-send ARGS='design-agent "Continue the design" --thread THREAD_ID --cwd /path/to/repo'""",)),
    Command("workflow-list", "List workflows and their step counts.", "orch", ("workflow", "list"),
            "The 9 default workflows are saved graphs seeded once: small-change, pr-completion, scope-options, feedback-analysis (internal), feedback, feature, feature-lite, feature-designed (Claude Design first) and design-system. ui-small, backend-feature, bugfix, review, research, prototype and backend-prototype were retired after the usage audit (make workflow-audit): the first start after the change deletes them once, keeping their revisions, together with the prototype-architect, prototype-implementer and prototype-ux-designer profiles, and they are not seeded again. Lists runnable definitions and those with problems. Temporary workflows from interview plans are not listed.",
            ("make workflow-list",)),
    Command("workflow-audit", "Show how often each workflow and agent profile was used.", "orch", ("workflow", "audit"),
            "Reads the local database without starting the service or agents and changes nothing. "
            "For each saved workflow it prints the number of tasks, the last use and a signal: active (used in the last 14 days), "
            "idle N days, never used, or keep for workflows the service starts itself (feedback-analysis, feedback, scope-options, pr-completion, design-system). "
            "Workflows that tasks used but that no longer exist are listed as gone. "
            "For each agent profile it prints agent runs (fallback agents count toward their profile), the last use and the saved workflows that use it. "
            "Both tables list source files that mention the quoted name, excluding tests and the built-in seed definitions. "
            "--json prints the same data as JSON.",
            ("make workflow-audit", "make workflow-audit ARGS='--json'")),
    Command("workflow-run", "Run a named workflow with variables and a target directory.", "orch", ("workflow", "run"),
            "In saved graph workflows, agents whose result a person reviews also return a plain-language summary that the approval shows first; the full result passes unchanged to later nodes and implementers. "
            "Default workflows are saved graphs seeded once. Their step structure and fixed settings are kept; description and step limit are editable on the Workflows page. Deletion is permanent; the task default small-change returns Unknown workflow until that name is recreated. Requires NAME. Repeat --var/-v KEY=VALUE for workflow inputs. --cwd sets the target repository; "
            "feature-lite is a saved graph seeded on first start and changed in the workflow builder; deleting it is permanent. It keeps UX and architecture planning and developer approval, implements once, reports advisory findings from the advisory-reviewer role, and waits for manual acceptance, where requested fixes return to the implementer. It runs no QA or publication. "
            "design-system is a saved graph that creates or changes the repository design system in design-system/ (rules, tokens.json and component guidelines in the Claude Design export layout). Start the prompt with the mode: (Mode: extract) documents what the code already uses, (Mode: scratch) defines a new visual language, (Mode: update) applies a change request. It proposes a direction and asks questions at a direction approval step (answers and live chat keep approval pending; Request changes reruns direction planning), builds the foundation and one reference component with the architect, has the writer profile (Sonnet, medium effort) fill in the remaining components, split across up to four parallel subagents when there are seven or more. Only about six basic components are built per run: the developer picks build now, list for later or drop for each proposed component in the approval panel, listed ones go into project/inventory.md, and the Design system page starts an update task that writes the ones a feature needs, checks the folder with python -m orchestrator.design_system_tools check (which also generates css/tokens.css via its tokens command), runs one advisory UX review and waits for acceptance. It edits only design-system/, never app code, and never publishes; merge the worktree to adopt it. The repository's Design system page starts these tasks and previews unmerged versions. "
            "feature and feature-lite accept -v design_file=/absolute/path/repo/design/<slug>: a design folder (design.json, BRIEF.md, tokens.json, screens/*.html) written by Claude Desktop from a brief made on the workspace's Design brief page. The UX agent reads it as direction, maps every element and token to the project's own components and tokens, and hands the architect a design spec in codebase terms; agents never copy the design's markup or styles. Without it the UX agent designs the experience itself. "
            "feature-designed is a saved graph that runs Claude Design first. It needs -v design_file=/absolute/path/repo/design/<slug> pointing at a folder prepared on the Design brief page (BRIEF.md, CONTRACT.md, INSTRUCTIONS.md). It starts an interactive claude '/design ...' session with --permission-mode acceptEdits and --disallowedTools Bash in that folder's checkout, as a terminal tab you can watch and type into, and waits until design.json is valid, canvas-url.txt exists and the session is quiet (60 minute default; -v claude_design_timeout_minutes=N changes it, -v claude_design_launch=desktop skips the terminal and only watches the folder). A Design Approval step shows the screens; Request changes sends your text into the same Claude session, and Approve hands the folder to the feature stages as design_file. Plan approval then passes on its own, with the reason recorded, when the approved folder is unchanged and the plan reports design_changes: none. Local only; never publishes. "
            "--roles-dir selects role definitions independently. Required roles are started within the owning task. "
            "Built-in workflow roles have no elapsed-time turn limit; max_turn_seconds=0 disables it, while a positive role value opts into a hard timeout. "
            "Cancellation and workflow step limits still apply. feedback-analysis is managed by Feedback Loop; it categorises feedback and returns clarification questions or an editable brief without implementing changes. "
            "scope-options prepares structured task splits without editing or checks; the dashboard previews explicit follow-up launches with publication disabled. feedback-analysis runs the analyst on Claude Opus when the claude CLI is available. Feedback approval runs the editable feedback graph workflow (planner with UX advisor, implementer, reviewer, QA), seeded on first start and changed in the workflow builder. It first verifies the saved approval and isolated Orch worktree, ignoring surrounding prompt whitespace and reporting the specific mismatch, then passes the captured evidence paths to its nodes. It never publishes or restarts the live service. "
            ""
            "small-change first records a read-only reviewer UX applicability assessment; a justified exemption permits implementation and correctness/usability review with one fix round, "
            "and generates its summary without another model call. It never publishes. small-change "
            "requires one clear outcome, straightforward acceptance criteria, a localized change using existing patterns and contracts, "
            "and a comfortably reviewable diff. Above five implementation files, explain why it remains small and continue if those conditions hold. "
            "Migrations, new background services or recovery systems, substantial contract or architectural changes, "
            "or dependencies or design decisions that break those conditions require escalation. A scope escalation waits for your choice "
            "(fix it in this task, split it into a new task, or accept and continue) instead of failing; a run with no task page to ask through stops as before. "
            "Findings that remain after one fix ask you to continue, guide, approve or stop; stop saves the reviewer's explanations in a failed checkpoint. Scope reports propose standalone prompts, context, "
            "required inputs and recommended workflows for retained and separate tasks. The task page can start each "
            "proposal explicitly in a new worktree from repository Main, with copied attachments and publication disabled, "
            "and shows a durable task link. Retries recover the same task. Old unstructured reports need manual submission. "
            "Continuing that checkpoint does not authorize additional implementation. "
            "pr-completion starts implementer and reviewer, publishes committed changes, "
            "and monitors/repairs CI. On GitHub, when the commit has a deployment, green also needs its preview URL to respond (401/403 from a protected preview counts); the URL is recorded as mr_preview_url. "
            "feature is an editable graph seeded on first start: a Claude UX brief, a Codex technical plan, developer plan approval, Codex implementation reviewed by Claude (which can escalate one material question to the architect), automated checks whose failures return to implementation and review, then developer acceptance. There are no screenshots or visual UX review in any seeded graph; the developer checks screens by hand, and stored copies of feature, feature-designed, feature-lite and feedback drop their capture and UX review steps once at startup (the previous version stays in the history, and running tasks keep theirs). It never publishes; run pr-completion afterwards. "
            "A task can trim these graphs with its lanes variable, which feedback approval sets from the approved routing: ui false skips the UX brief and UX advisor; mode quick skips the architect escalation. Code review, checks and approvals always run, and plan approval and acceptance list every skipped step with its reason. Stored copies of feature, feature-designed, feature-lite and feedback get these conditions once at startup. "
            "Each graph QA checks pass starts a fresh conversation. Permission-blocked reports require saved evidence of the original command, a scoped approval request and a restricted retry in that pass; missing evidence stops with Continue guidance rather than an infrastructure diagnosis. QA networking remains unchanged. "
            "The implement nodes of feature, feature-lite, feature-designed and feedback must report how_to_run (start command, URL or route, test data, env var names, setup and what to click), and acceptance shows it first. Stored copies of those graphs get it once at startup; edited wording is kept. "
            "Tasks started on an older graph version with a capture step still run it: QA screenshots the changed screens, and without Playwright it reports setup instructions once and the run continues. "
            "The plan is shown before checkout validation, including recovery of saved planning output from a failed first approval entry. "
            "Section TL;DRs keep review compact, with Read more controls and the full saved document preserved for implementation. "
            "Feedback can return to planning even when checkout validation fails. "
            "Existing uncommitted edits do not block planning; approval detects checkout content changes. Recovered plans without an initial snapshot "
            "capture the current checkout on explicit approval and verify it again before implementation. "
            "In every implementation flow the reviewer owns source approval. UX applicability or planning is required before edits; versioned records preserve criterion mappings through planning, approval, implementation, consultation, review and repairs. Missing records stop with retained evidence; legacy runs receive explicit reassessment. "
            "Revisions, including source revisions after QA repairs, return directly to the reviewer until approval, subject to revision and step limits. "
            "Before final QA, the implementer prepares checkout-local dependencies and correct Python imports, supplies tool paths, and preserves source and existing edits. Dependency/import-path-only QA blockers permit one setup repair and fresh check pass per cycle without a new source commit. In-scope source, manifest or lockfile blockers from setup or QA use the existing three-round repair budget, then fresh source approval, preparation and QA; external or persistent setup blockers stop with recovery guidance. Installation and testing restrictions still apply. "
            "Unclear decisions stop without requesting implementation; unchanged rejected commits stop with the implementer report. "
                        "Only material decisions trigger a scoped UX or architecture consultation. "
            "Substantial UI work can receive one final advisory UX report: QA first tries to capture screenshots at desktop and phone widths "
            "plus an axe scan from a disposable copy of the task commit, then the UX designer reports each criterion as met, unmet or not verifiable. "
            "Violations remain unresolved follow-up work without another revision cycle, and the completion report lists them. "
            "When the app cannot start, the report proceeds from source and lists visual checks as outstanding. "
            "Completion compiles saved reports without another architect assignment. Publication "
            "requires code approval for the current commit, not UX approval. Incomplete agent turns cannot enter review. Implementation handoff and source review use the committed revision while preserving unrelated working edits; reviewers must inspect Git objects and reject requested changes missing from the commit. Final QA discloses local edits in its evidence; publication pushes approved commits while preserving those edits. small-change, feature, and pr-completion "
            "reuse a selected worktree or create one from Main with task words and a unique suffix in its branch and folder name, shared by implementation, review, QA, and publication. "
            "Review uses the selected publication target even when the task branch differs. "
            "Existing PR/MR source and target branches are resolved before isolation and preserved when publishing from the task checkout. "
            "Worktrees and session history survive shutdown. Web deletion verifies a private archive before removal; "
            "failed captures retain the checkout. After checkout removal, managed attachments for all tasks owned by that worktree are permanently purged; purge failures remain retryable and history cannot restore files. Completing or archiving a task retains attachments; restarting independently copies available files. Codex backends require lsof and verify listener ownership before connecting. "
            "In the web monitor, Continue workflow retries the unfinished step using saved outputs and threads with the current workflow definition when the saved step exists or has a supported review migration; older review gates migrate to fresh reviewer approval while retaining completed implementation, and continuation authorizes fresh final validation; Restart run starts over. After checkout removal, Restart offers the repository's active Main workspace with normal task isolation and requires explicit omission of unavailable attachments. At its step budget the run pauses; Continue workflow can explicitly approve 20 more steps, including for older limit-failed runs with checkpoints. Continuation may publish when publication was enabled in the original inputs. "
            "See docs/pr-completion.md for its inputs.",
            ("""make workflow-run ARGS='feature -v task_description="Add OAuth login" --cwd /path/to/repo'""",
             """make workflow-run ARGS='pr-completion --cwd /path/to/repo --roles-dir ./roles -v required_checks=Vercel'""")),
    Command("workflow-show", "Show a saved workflow's phase, token use and cost per step, and CI report.", "orch", ("workflow", "show"),
            "Requires RUN_ID, or a task ID to show that task's latest run. Reads saved state, including PR/MR URL, "
            "CI SHA/status, repair counts and errors, without starting agents. Graph workflow runs also list each "
            "step's runs, models, input, cached and output tokens, minutes and cost. Claude steps show the cost the "
            "Claude CLI reports (subagents included); Codex steps show an estimate from token counts, marked (est.).",
            ('make workflow-show ARGS="RUN_ID"', 'make workflow-show ARGS="TASK_ID"')),
    Command("skill-list", "List skills, optionally filtered by role.", "orch", ("skill", "list"),
            "Reads available built-in and project skill definitions. Use --role ROLE to filter them.",
            ("make skill-list", 'make skill-list ARGS="--role reviewer"')),
    Command("skill-run", "Run a skill using a role and input variables.", "orch", ("skill", "run"),
            "Requires NAME ROLE. Repeat -v KEY=VALUE for template inputs. Accepts --cwd and --no-supervise; "
            "supervision is enabled by default. Starts a saved non-task role agent on demand inside a leased task in a Git checkout.",
            ("""make skill-run ARGS='investigate-bug architect -v bug_description="OOM on uploads" --cwd /path/to/repo'""",)),
    Command("audit-turns", "Show recent turns with timing and token usage.", "orch", ("audit", "turns"),
            "Defaults to 20 recent turns. --limit/-n changes the count. The CLI currently accepts --role "
            "but does not apply that filter to the timeline.",
            ('make audit-turns ARGS="-n 50"',)),
    Command("audit-costs", "Show recorded token usage and estimated costs.", "orch", ("audit", "costs"),
            "Prints totals, cached tokens, average cost, and maximum turn cost. Use --role ROLE to filter.",
            ("make audit-costs", 'make audit-costs ARGS="--role implementer"')),
    Command("audit-quality", "Show supervision acceptance rates and response quality.", "orch", ("audit", "quality"),
            "Reports supervised turn counts, acceptance/rejection rates, noise, length, and duration. "
            "Use --role ROLE to filter.",
            ("make audit-quality", 'make audit-quality ARGS="--role reviewer"')),
    Command("install", "Create .venv if needed and install the Python project.", "install", (),
            "Uses the Python interpreter running this catalog to create .venv, then runs .venv/bin/python "
            "-m pip install -e '.[dev]' with any ARGS. The dev extra adds pyflakes for make lint-python. Choose Python 3.12+ with PYTHON=python3.12. "
            "An existing environment is reused. Agent execution also needs codex and/or claude on PATH.",
            ("make install PYTHON=python3.12",)),
    Command("web-install", "Install frontend dependencies from the lockfile.", "npm", ("ci",),
            "Runs npm ci in web/. Requires Node 20.19+ or 22.12+. Replaces node_modules using the lockfile.",
            ("make web-install",)),
    Command("dev", "Start repository navigation, task conversations, and the monitor.", "npm", ("run", "dev"),
            "Runs Vite in web/ with compact task navigation, a reversible task Archive, and task-scoped participant history. "
            "Tasks awaiting input remain visible beneath collapsed workspace groups with their review or input status. "
            "Worktree removal remains a separate confirmed operation. The toolbar can start, stop, or restart this checkout's backend on port 8420 while Vite stays running. "
            "Controls require a local same-origin connection, python3, lsof, ps, and an installed .venv. Start and restart first run the startup checks (make lint-python and make smoke); a failure shows the output under Details and leaves the running backend alone. "
            "Stop and restart let running agent turns and interviewer answers finish first, for up to 2 minutes, while new work waits. If turns are still running then, nothing is stopped and the menu offers Force, which interrupts them. "
            "Backend launches write to .backend.log; stop/start retains launch arguments while Vite stays running, and restart preserves the current CLI arguments. "
            "Launches use this checkout's .venv/bin/python and include its src directory on PYTHONPATH; agent processes it starts drop that entry so checks in other checkouts import their own sources; restart checks backend imports and runs the startup checks with that same interpreter before stopping the current process. "
            "The development server proxies /api and /health to that API. Start new task defaults to the Interviewer: one ongoing chat per checkout that answers questions, works on ideas, makes changes and plans bigger work. The server keeps the chat and runs each answer, so it goes on after you leave the page; Stop ends an answer and Try again repeats one that failed or was cut off by a restart. The interviewer has full access: it edits files in the checkout, runs commands as your user without a sandbox and uses the network, and it is told to ask before pushing, merging or deleting. While another agent works in the checkout it only reads, and a read-only sandbox on the task-interviewer profile makes that permanent. Ask for a plan and it writes a task plan the server validates (dependencies, model and effort choices); tell it to start the plan, or press Start. The interviewer never uses saved workflows: it builds each workflow item's graph itself from agent and human nodes, choosing the order, profiles, models and effort. One rule is enforced: profiles that write to the checkout run on Codex (mechanical work) and read-only profiles run on Claude (thinking). Claude Design nodes are refused. Items that change how a screen looks get one capture node between implement and review: QA screenshots up to three named screens at one or two widths, plus the matching design screens when the item builds from a design folder, and the reviewer compares each pair. Before the first agent node of such a task, a Check screenshot capture step starts the app once in the agent sandbox and screenshots its start page; a pass is remembered per repository and backend code version for 7 days, the data it found is passed to later captures, and a failure stops the task at once with the reason (Continue checks again). Capture uses the shared Playwright runner, which waits for network requests to settle, can screenshot one element (scrolling inner panels to it), drag between elements, and reports elements cut off by a scroll box; evaluate values reach the reviewer even when QA leaves them out. A capture that misses requested states, design references or measurements is retried once, and a reviewer can send a bad capture back to the capture step (once per commit, outside the step budget). Missing screenshots never block a review: the reviewer decides from source and lists the visual checks that remain. The interviewer skips it for trivial visual changes and backend work and says why in the rationale. Every workflow it builds is recorded when its item starts; the Rated workflows page (GET /api/interview-workflows, POST /api/interview-workflows/{name}/vote) lets you mark each good or bad with a note, and the interviewer gets the latest rated ones as examples to copy or avoid. "
            "The plan shows as a diagram with Start, Change something and Open in Advanced. Each built workflow lives only in that task's settings and stays out of workflow lists until Save as workflow on the task makes it permanent. "
            "A plan with more than one item starts as a mission: items that wait for nothing start at once, each in its own worktree, a dependent item branches from its first upstream item and starting it early is refused with what it waits for. An item also refuses to start, with the reason shown on it, while the backend runs older code than its repository (every dashboard page then shows a Restart the backend notice, and GET /health reports code.stale) or while the Claude or Codex CLI an item's agents use is not logged in. "
            "Each agent item gets only its own Done when lines, so a backend item is never judged against UI criteria. "
            "A human design step names its design/<slug>/ folder and shows Waiting for design until that folder exists, Design incomplete with what is missing (design.json, a listed screen, BRIEF.md or tokens.json, or files changed in the last minute), and is done when the folder is complete or you mark it done; dependent feature items then receive that folder. The mission page shows live item statuses, Start and Mark done actions, task links and the suggested merge order. Change plan on the mission page reopens the interviewer with the mission's current plan and step statuses; Apply to mission (POST /api/missions/{id}/plan) swaps in the revised plan: done steps keep their results, failed or cancelled steps restart from the new definition, dropped steps are removed (running ones must be stopped first), a running step keeps its task until Start over, and every ready agent step starts. "
            "The Advanced composer is unchanged and defaults to small-change "
            "with local commits and no publication. Scope stops show suggested task splits with standalone prompts, recommended workflows, "
            "required inputs, explicit start buttons and persistent links to accepted tasks. "
            "Before QA, the implementer prepares checkout-local dependencies and Python source resolution and hands off tool paths. Dependency/import-path-only blockers permit one setup repair per validation cycle without a source commit. In-scope source, manifest or lockfile blockers from setup or QA enter the existing bounded implementation repair and source review path before fresh preparation and QA; installation restrictions remain in force. "
            "Material UX impact in small-change stops with feature scope proposals. Implementation workflows finish with applicable QA checks and up to three validation repairs per accepted cycle. QA may request scoped execution approval and retry a sandbox-restricted command once per pass, subject to task/repository restrictions and approval decisions. Failed checks reach the implementer even alongside environment blockers; failures that also fail on the base commit are listed as pre-existing and do not block; unchanged repeat failures ask you before another repair, and unresolved blockers stop with task-page recovery guidance. Publication is "
            "required for pr-completion. The monitor remains read-only.",
            ("make dev", 'make dev ARGS="--port 5174"')),
    Command("preview", "Serve the production web build locally.", "npm", ("run", "preview"),
            "Runs Vite preview in web/. Run make build first. Local toolbar controls can start, stop, or restart this checkout's API on port 8420, after the startup checks pass and running agent turns finish (Force interrupts them); launches write to .backend.log.",
            ("make preview", 'make preview ARGS="--port 4174"')),
    Command("typecheck", "Check frontend TypeScript without emitting files.", "npm", ("run", "typecheck"),
            "Runs the web package's TypeScript compiler with --noEmit.",
            ("make typecheck",)),
    Command("build", "Check TypeScript and build the production web assets.", "npm", ("run", "build"),
            "Runs the web build script, which typechecks before running Vite. Output goes to web/dist/.",
            ("make build",)),
    Command("test", "Run the frontend Vitest suite once.", "npm", ("test",),
            "Runs the web test script in non-watch mode. ARGS can select a test file or pass Vitest options.",
            ("make test", 'make test ARGS="--reporter verbose"')),
    Command("tokens", "Regenerate the design-system CSS tokens from tokens.json.", "npm", ("run", "tokens"),
            "Writes design-system/css/tokens.css from design-system/project/tokens.json, which is the source of truth for "
            "colors (dark and light), shadows, spacing, radius, sizes and type styles. Run it after every tokens.json change, "
            "then copy changed values into web/src/styles/tokens.css; make lint-css reports any value that disagrees. "
            "Needs only Node, not installed dependencies.",
            ("make tokens",)),
    Command("web-e2e", "Run the dashboard's Playwright tests on fake data.", "npm", ("run", "e2e", "--"),
            "Starts Vite on ORCH_UI_PORT (default 4319) and opens the dashboard at 400px and 1280px wide in light and dark. "
            "Every API call is faked (web/e2e/orch.ts), so no backend, project or agent is used. The tests check content and "
            "actions and compare screenshots under web/e2e/*-snapshots/. A missing screenshot is written and fails that first "
            "run; delete a file to have it taken again, or pass ARGS='--update-snapshots' to replace every changed one. Screenshots belong to macOS, "
            "so take them there. First run make web-install, then npx playwright install chromium in web/. "
            "During workflow tasks Orch runs these tests itself between implementation and review (docs/ui-tests.md).",
            ("make web-e2e", "make web-e2e ARGS='task.e2e.ts'", "make web-e2e ARGS='--update-snapshots'")),
    Command("lint-css", "Check that app CSS uses design tokens and the token files agree.", "npm", ("run", "lint:css"),
            "Fails when design-system/css/tokens.css is stale, when a color, shadow, spacing, radius or size in "
            "web/src/styles/tokens.css differs from tokens.json, or when any other stylesheet in web/src uses a raw color "
            "(hex, rgb(), hsl(), oklch() and similar, or a named color) instead of var(--token). "
            "color-mix() of tokens and relative colors built from a token are allowed. Each problem prints with its file and line. "
            "Needs only Node, not installed dependencies.",
            ("make lint-css",)),
    Command("lint-python", "Fail on Python errors that would crash at runtime, such as undefined names.", "python",
            ("scripts/lint_python.py",),
            "Runs pyflakes over src and scripts (pass other paths in ARGS). Undefined names, syntax errors, names used "
            "before assignment and similar runtime errors fail the check. Style warnings such as unused imports are "
            "counted but do not fail; ARGS='--all' prints them. Needs the dev extra from make install. "
            "Backend start and restart run this check first.",
            ("make lint-python", "make lint-python ARGS='--all'", "make lint-python ARGS='src/orchestrator/workflows'")),
    Command("smoke", "Run every seeded graph workflow end to end with scripted agents.", "python",
            ("-m", "unittest", "discover", "-s", "tests", "-p", "test_graph_smoke.py"),
            "Runs tests/test_graph_smoke.py: feedback, feature, feature-lite, feature-designed and design-system "
            "run through the real engine, SQLite state, Git and role files, with scripted agents (agents/fake.py) "
            "and auto-answered approvals. Scenarios: each graph's happy path, a repository without commits, review "
            "and acceptance loops back to implementation, a reply repaired after a missing result block, seeded graphs "
            "taking no screenshots even for UI changes, an older stored graph's capture step reporting missing Playwright only once, a usage limit on both providers "
            "pausing the run and resuming it, a repeated blocked result asking the person, blocked checks getting one "
            "environment-preparation turn, a reviewer still requesting changes after one fix asking the person, small low-risk changes skipping review, screenshots that never come not blocking review, "
            "an approved design skipping plan approval, findings without cause, origin and fix being sent back, a restart "
            "while waiting for plan approval, and startup cleanup of runs left by a dead service. "
            "No provider, network or live service is used. Backend start and restart run this check first.",
            ("make smoke",)),
    Command("test-python", "Run Python tests with unittest discovery.", "python", ("scripts/run_python_tests.py",),
            "Uses .venv/bin/python if installed, otherwise the catalog interpreter, with this checkout's src first on PYTHONPATH. ARGS adds unittest "
            "discovery options, such as -p to select a filename pattern. The runner verifies and prints this checkout or export as the orchestrator import origin before discovery.",
            ("make test-python", """make test-python ARGS='-p "test_api*.py"'""")),
)


def show_help() -> None:
    print("Usage: make TARGET [ARGS='arguments'] [ORCH_ARGS='global options']")
    print("\n  help              List all commands with one-sentence descriptions.")
    for command in COMMANDS:
        print(f"  {command.name:<18}{command.summary}")
    print("\nDetailed help: make TARGET help")


def show_command(command: Command) -> None:
    print(f"\n{command.name}: {command.summary}\n  {command.details}")
    if command.backend == "orch":
        print(f"  Wraps: orch {' '.join(command.argv)}")
        print("  Global options: ORCH_ARGS='--config config.toml --log-level DEBUG'.")
        print(f"  Native option help: make {command.name} ARGS='--help'.")
    elif command.backend == "npm":
        print(f"  Wraps: npm {' '.join(command.argv)} (in web/).")
    for example in command.examples:
        print(f"  Example: {example}")


def run(command: Command) -> int:
    args = shlex.split(os.environ.get("ARGS", ""))
    if command.startup_checks:
        local = ROOT / ".venv/bin/python"
        sys.path.insert(0, str(ROOT / "scripts"))
        from restart_gate import run_checks
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT / "src"), os.environ.get("PYTHONPATH")]))}
        try:
            run_checks(str(local) if local.exists() else sys.executable, env=env, echo=True)
        except RuntimeError as exc:
            print(f"Not starting. {exc}", file=sys.stderr)
            return 1
    cwd = ROOT
    if command.backend == "orch":
        local = ROOT / ".venv/bin/orch"
        executable = os.environ.get("ORCH") or (str(local) if local.exists() else "orch")
        argv = [executable, *shlex.split(os.environ.get("ORCH_ARGS", "")), *command.argv, *args]
    elif command.backend == "npm":
        cwd = ROOT / "web"
        argv = [os.environ.get("NPM") or "npm", *command.argv]
        if args:
            argv.extend(["--", *args])
    else:
        local = ROOT / ".venv/bin/python"
        if command.backend == "install":
            if not local.exists():
                subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], cwd=ROOT, check=True)
            argv = [str(local), "-m", "pip", "install", "-e", ".[dev]", *args]
        else:
            argv = [str(local) if local.exists() else sys.executable, *command.argv, *args]
    env = os.environ.copy()
    if command.backend != "npm":
        # An inherited PYTHONPATH can point at another checkout's src and
        # shadow this one, so this checkout's sources always come first.
        source = str(ROOT / "src")
        env["PYTHONPATH"] = source + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return subprocess.call(argv, cwd=cwd, env=env)


def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else "help"
    if target == "--targets":
        print(" ".join(command.name for command in COMMANDS))
    elif target == "help":
        show_help()
    else:
        command = next((item for item in COMMANDS if item.name == target), None)
        if command is None:
            raise ValueError(f"Unknown command: {target}")
        if "--help-mode" in sys.argv[2:]:
            show_command(command)
        else:
            return run(command)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
