# Header Assistant feedback handoff

The approved criteria are implemented in source. Automated checks and browser
acceptance have not run, as required by the assignment's testing boundary.

| Criterion | Implemented outcome and source | Pending acceptance |
| --- | --- | --- |
| AC-1 | Page triggers removed in WorkspacePage, TaskPage, WorkflowsPage, AgentProfilesPage, WorktreeInstance and DevSetupEditor. The former chat-button components and DevSetupChat are deleted. | Check open and closed tasks, both builders and the Files editor. |
| AC-2 | useWorkspaceChat.ts registers General chat with the Branch chip, original workspace suggestions and provider defaults. | Header and ⌘J on a workspace. |
| AC-3 | useTaskChat registers a primary task mode even while checkout details load; navigation.ts selects primary before fallback. | Failed, paused and interrupted tasks. |
| AC-4 | useInvestigateMode registers one mode suggestion, autoStart, Findings and the existing fix-task card. pageOffers deduplicates and hides the active target. | One initial request, Findings editing and fix-task creation. |
| AC-5 | useDevSetupMode and agents.ts use the existing chat and PUT endpoints. DevSetupProposal previews files. WorktreeInstance registers the mode on workspace and closed-task pages; DevSetupSheet is Files-only. | Missing/invalid setup, failed log attachment/removal, overwrite decline/accept and validation results. |
| AC-6 | AssistantPanel and AssistantProvider switch to workspace General with empty model/effort, remember the origin page and retain the role session through Back to. OrchGeneralChat registers the fallback. | Task, Investigate, both builders and Docker round trips, including reload. |
| AC-7 | AssistantPanel offers Start general chat on pages without a registered mode. | Overview, Tasks and builder list pages. |
| AC-8 | navigation.generalTarget and AssistantPanel keep unavailable controls focusable, aria-disabled and described by a visible reason. | Keyboard focus and unavailable/loading/error cases. |
| AC-9 | AssistantPanel renders Suggested actions above the composer after messages; existing or newly imported histories receive a prefill. | Resume an old Investigate or Docker conversation without an unsolicited send. |
| AC-10 | AssistantProvider preserves the storage schema, adds optional pages/back, imports legacy Docker messages/cards once and announces switches. Panel focus follows switches; shortcut/Escape handlers remain. | Existing storage, legacy Docker import, reload, focus return and screen reader announcement. |
| AC-11 | AssistantPanel empty copy points to General chat. | Check empty state wording. |
| AC-12 | navigation.test.ts adds primary-order, active resume, raw/encoded General paths, filtering/deduplication and General target cases; original tests remain. | Run tests only in an authorized QA pass. |
| AC-13 | api/assistant.py adds GET /api/assistant/orch-workspace, reusing feedback.target_cache/target_workspace and checking active/path availability. FeedbackService is unchanged. | Active Main and unavailable/error responses. |

No UX criteria were dropped. Two supporting details extend the listed files:
useAssistantMode notifies the panel when polling changes registered suggestions,
and the existing reply type in web/src/types.ts is renamed DevSetupReply so the
removed component name has no remaining source references. Task chat registration
also covers the checkout-loading interval to preserve the primary rule.
No design-system components or tokens changed; existing Button, Card, Notice,
chips, Sheet and proposal preview styles are reused.

## Run locally with disposable data

These are person-run instructions, not commands executed during implementation.
Use Python 3.12+, Node 20.19+ or 22.12+, Git and the declared project dependencies.
From the selected task worktree, install missing dependencies with `make install`
and `make web-install`. A provider CLI (Claude or Codex) must already be installed
and signed in using its own normal login. No new application secret or environment
variable containing a secret is required. Docker proposal generation uses the
repository's dev-environment role; Docker Desktop, OrbStack or Colima with Compose
is needed to validate proposals and start test instances.

Create a private temporary Orch repository and config. This keeps General chat
and any test agents away from the original Main checkout and live runtime data.

```sh
cd /Users/arturingelevic/.codex-orchestrator/worktrees/feedback-make-the-header-assistant-the-only-chat-8fa3206e3771
export ASSISTANT_SOURCE="$PWD"
export ASSISTANT_SANDBOX="$(mktemp -d /tmp/orch-assistant-feedback.XXXXXX)"
git clone --no-hardlinks "$ASSISTANT_SOURCE" "$ASSISTANT_SANDBOX/orch-main"
python3 - <<'PY'
import json
import os
from pathlib import Path
root = Path(os.environ['ASSISTANT_SOURCE'])
tmp = Path(os.environ['ASSISTANT_SANDBOX'])
config = {
    'data_dir': str(tmp / 'data'),
    'roles_dir': str(root / 'roles'),
    'workflows_dir': str(tmp / 'workflows'),
    'project_dir': str(tmp / 'orch-main'),
    'feedback_repository_path': str(tmp / 'orch-main'),
    'browse_roots': [str(tmp)],
    'base_port': 19401,
    'browser_origins': ['http://127.0.0.1:5179'],
}
(tmp / 'config.toml').write_text(''.join(f'{key} = {json.dumps(value)}\n' for key, value in config.items()))
# Reuse Tailwind and aliases, but exclude the live backend-control plugin.
(tmp / 'vite.config.mts').write_text(
    f'import original from {json.dumps(str(root / "web/vite.config.ts"))};\n'
    'export default {...original, plugins: [original.plugins[0]], '
    'server: {host: "127.0.0.1", port: 5179, strictPort: true, proxy: {'
    '"/api/terminal/ws": {target: "ws://127.0.0.1:18429", ws: true}, '
    '"/api": {target: "http://127.0.0.1:18429", changeOrigin: true}, '
    '"/health": {target: "http://127.0.0.1:18429", changeOrigin: true}}}};\n'
)
print(f'Sandbox: {tmp}')
PY
make start ORCH_ARGS="--config $ASSISTANT_SANDBOX/config.toml" ARGS="--api-port 18429 --cwd $ASSISTANT_SANDBOX/orch-main --roles-dir $ASSISTANT_SOURCE/roles"
```

The start command performs the repository's normal lint/smoke startup gate. Leave
it running. In another terminal, use the printed sandbox path:

```sh
cd /Users/arturingelevic/.codex-orchestrator/worktrees/feedback-make-the-header-assistant-the-only-chat-8fa3206e3771
export ASSISTANT_SANDBOX=/tmp/orch-assistant-feedback.REPLACE_WITH_PRINTED_SUFFIX
make dev ARGS="--config $ASSISTANT_SANDBOX/vite.config.mts --host 127.0.0.1 --port 5179 --strictPort"
```

Open http://127.0.0.1:5179/. The first Assistant lookup registers the disposable
Orch Main workspace. `curl http://127.0.0.1:18429/api/assistant/orch-workspace`
returns its workspace ID; open `/workspaces/<workspace_id>` for the workspace
case. Open `/tasks`, `/workflows/new` and `/profiles/new` for folderless and
builder cases. Use only tasks and worktrees created in this temporary service.
No failed-task or failed-instance fixtures are seeded by this change; create
failed, paused and interrupted runs and a worktree with a failed test instance
in this disposable repository before accepting those cases. Do not copy the
live database. General chat should report the disposable folder when asked for
its working directory.

On each page, open the header Assistant or press ⌘J, check the criterion table,
switch to General and back, and confirm the original history remains. For Docker,
use a worktree without `.orch/dev/compose.yaml`, request setup, preview the files,
apply, then open Edit Docker setup. Revisit an existing proposal to check prefill
and overwrite confirmation. On a failed instance, check the removable log chip
and `include_log: true` in the chat request. Seed legacy localStorage only on the
5179 origin if checking migration. Use Ctrl+C in these two terminals to stop only
the disposable services. No deployment is needed.
