"""Ordered, additive migrations. Historical records without evidence stay unowned."""
from __future__ import annotations

VERSION = 23
MIGRATIONS = {2: """
CREATE TABLE repositories (
 repository_id TEXT PRIMARY KEY, name TEXT NOT NULL, main_path TEXT NOT NULL UNIQUE,
 common_dir TEXT NOT NULL UNIQUE, available INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE workspaces (
 workspace_id TEXT PRIMARY KEY, repository_id TEXT NOT NULL REFERENCES repositories(repository_id),
 kind TEXT NOT NULL CHECK(kind IN ('main','worktree')), path TEXT NOT NULL UNIQUE,
 branch TEXT, base_commit TEXT, status TEXT NOT NULL DEFAULT 'active',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX repository_main ON workspaces(repository_id) WHERE kind='main';
CREATE TABLE tasks (
 task_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 title TEXT NOT NULL, prompt TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('agent','workflow')),
 status TEXT NOT NULL DEFAULT 'queued', phase TEXT NOT NULL DEFAULT 'Queued',
 settings_json TEXT NOT NULL, idempotency_key TEXT UNIQUE, fingerprint TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT
);
ALTER TABLE agents ADD COLUMN task_id TEXT REFERENCES tasks(task_id);
ALTER TABLE agents ADD COLUMN parent_agent_id TEXT REFERENCES agents(agent_id);
ALTER TABLE agents ADD COLUMN retired_at TEXT;
ALTER TABLE threads ADD COLUMN task_id TEXT REFERENCES tasks(task_id);
ALTER TABLE threads ADD COLUMN step_execution_id TEXT;
ALTER TABLE workflow_runs ADD COLUMN task_id TEXT REFERENCES tasks(task_id);
ALTER TABLE work_items ADD COLUMN task_id TEXT REFERENCES tasks(task_id);
CREATE TABLE step_executions (
 execution_id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(task_id),
 run_id TEXT NOT NULL REFERENCES workflow_runs(run_id), step_id TEXT NOT NULL,
 attempt INTEGER NOT NULL, parent_id TEXT REFERENCES step_executions(execution_id),
 dependencies_json TEXT NOT NULL DEFAULT '[]', agent_id TEXT REFERENCES agents(agent_id),
 thread_id TEXT REFERENCES threads(thread_id), status TEXT NOT NULL,
 output_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE task_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT REFERENCES tasks(task_id),
 agent_id TEXT REFERENCES agents(agent_id), thread_id TEXT, turn_id TEXT, item_id TEXT,
 kind TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE input_requests (
 request_id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(task_id), agent_id TEXT REFERENCES agents(agent_id),
 execution_id TEXT REFERENCES step_executions(execution_id), kind TEXT NOT NULL,
 prompt TEXT NOT NULL, options_json TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'pending',
 response_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE archives (
 archive_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 path TEXT, checksum TEXT, stage TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE workspace_leases (
 workspace_id TEXT PRIMARY KEY REFERENCES workspaces(workspace_id), task_id TEXT NOT NULL REFERENCES tasks(task_id)
);
CREATE INDEX tasks_workspace ON tasks(workspace_id, created_at);
CREATE INDEX agents_task ON agents(task_id);
CREATE INDEX events_task_cursor ON task_events(task_id,id);
CREATE INDEX events_agent_cursor ON task_events(agent_id,id);
CREATE INDEX steps_run ON step_executions(run_id,created_at);
CREATE INDEX input_task ON input_requests(task_id,status);
""", 3: """
ALTER TABLE workspace_leases ADD COLUMN owner_pid INTEGER;
ALTER TABLE workspace_leases ADD COLUMN owner_started TEXT;
ALTER TABLE tasks ADD COLUMN owner_pid INTEGER;
ALTER TABLE tasks ADD COLUMN owner_started TEXT;
ALTER TABLE agents ADD COLUMN owner_pid INTEGER;
ALTER TABLE agents ADD COLUMN owner_started TEXT;
ALTER TABLE archives ADD COLUMN owner_pid INTEGER;
ALTER TABLE archives ADD COLUMN owner_started TEXT;
""", 4: """
ALTER TABLE tasks ADD COLUMN last_turn_json TEXT;
CREATE TABLE task_agents (
 task_id TEXT NOT NULL REFERENCES tasks(task_id), agent_id TEXT NOT NULL REFERENCES agents(agent_id),
 PRIMARY KEY (task_id,agent_id)
);
CREATE TABLE task_threads (
 task_id TEXT NOT NULL REFERENCES tasks(task_id), thread_id TEXT NOT NULL REFERENCES threads(thread_id),
 PRIMARY KEY (task_id,thread_id)
);
INSERT OR IGNORE INTO task_agents SELECT task_id,agent_id FROM agents WHERE task_id IS NOT NULL;
INSERT OR IGNORE INTO task_agents SELECT task_id,agent_id FROM threads WHERE task_id IS NOT NULL;
INSERT OR IGNORE INTO task_agents SELECT e.task_id,e.agent_id FROM task_events e JOIN agents a USING(agent_id) WHERE e.task_id IS NOT NULL;
INSERT OR IGNORE INTO task_agents SELECT t.task_id,a.agent_id FROM tasks t JOIN agents a ON a.agent_id=json_extract(t.settings_json,'$.legacy_agent_id');
INSERT OR IGNORE INTO task_threads SELECT task_id,thread_id FROM threads WHERE task_id IS NOT NULL;
INSERT OR IGNORE INTO task_threads SELECT e.task_id,e.thread_id FROM task_events e JOIN threads t USING(thread_id) WHERE e.task_id IS NOT NULL;
""", 5: """
CREATE TABLE workspace_merges (
 operation_id TEXT PRIMARY KEY, repository_id TEXT NOT NULL REFERENCES repositories(repository_id),
 source_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 destination_workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 source_branch TEXT NOT NULL, source_sha TEXT NOT NULL, destination_path TEXT NOT NULL,
 destination_sha TEXT NOT NULL, fingerprint TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('accepted','running','merged','already_integrated','failed','recovery_required')),
 resulting_sha TEXT, error_code TEXT, error_message TEXT, diagnostics TEXT,
 conflict_paths_json TEXT NOT NULL DEFAULT '[]',
 owner_pid INTEGER NOT NULL, owner_started TEXT NOT NULL, git_pid INTEGER, git_started TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT
);
CREATE INDEX workspace_merge_latest ON workspace_merges(source_workspace_id,created_at DESC);
CREATE INDEX workspace_merge_destination ON workspace_merges(destination_workspace_id,created_at DESC);
CREATE UNIQUE INDEX repository_merge_pending ON workspace_merges(repository_id)
 WHERE state IN ('accepted','running','recovery_required');
""", 6: """
ALTER TABLE tasks ADD COLUMN archived_at TEXT DEFAULT NULL;
CREATE INDEX tasks_visible_workspace ON tasks(workspace_id,task_id DESC) WHERE archived_at IS NULL;
CREATE INDEX tasks_archived_cursor ON tasks(task_id DESC) WHERE archived_at IS NOT NULL;
""", 7: """
ALTER TABLE workspace_merges ADD COLUMN commit_changes INTEGER NOT NULL DEFAULT 0;
ALTER TABLE workspace_merges ADD COLUMN changes_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE workspace_merges ADD COLUMN commits_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE workspace_merges ADD COLUMN phase TEXT NOT NULL DEFAULT 'merge';
""", 8: """
CREATE TABLE attachment_drafts (
 draft_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 task_id TEXT REFERENCES tasks(task_id), state TEXT NOT NULL DEFAULT 'open',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE attachments (
 attachment_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL REFERENCES attachment_drafts(draft_id),
 task_id TEXT REFERENCES tasks(task_id), filename TEXT NOT NULL, storage_key TEXT NOT NULL UNIQUE,
 media_type TEXT NOT NULL DEFAULT 'application/octet-stream', byte_count INTEGER NOT NULL DEFAULT 0,
 sha256 TEXT, width INTEGER, height INTEGER,
 state TEXT NOT NULL CHECK(state IN ('uploading','ready','deleting','deleted','failed')),
 error TEXT, writer_pid INTEGER, writer_started TEXT, created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE task_messages (
 message_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id),
 origin TEXT NOT NULL CHECK(origin IN ('initial','followup','input_response')),
 text TEXT NOT NULL, response_json TEXT, input_request_id TEXT UNIQUE REFERENCES input_requests(request_id),
 idempotency_key TEXT, fingerprint TEXT NOT NULL, delivery_state TEXT NOT NULL DEFAULT 'accepted',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(task_id,idempotency_key)
);
CREATE TABLE message_attachments (
 message_id TEXT NOT NULL REFERENCES task_messages(message_id),
 attachment_id TEXT NOT NULL REFERENCES attachments(attachment_id), position INTEGER NOT NULL,
 PRIMARY KEY(message_id,attachment_id), UNIQUE(message_id,position)
);
CREATE INDEX attachment_task ON attachments(task_id,created_at);
CREATE INDEX attachment_draft ON attachments(draft_id,state);
CREATE INDEX draft_expiry ON attachment_drafts(state,expires_at);
CREATE INDEX messages_task ON task_messages(task_id,created_at);
""", 9: """
ALTER TABLE tasks ADD COLUMN submission_workspace_id TEXT REFERENCES workspaces(workspace_id);
UPDATE tasks SET submission_workspace_id=(
 SELECT workspace_id FROM workspaces
 WHERE path=json_extract(tasks.settings_json,'$.variables.cwd')
);
""", 10: """
CREATE TABLE workflow_recoveries (
 incident_id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(task_id),
 run_id TEXT NOT NULL REFERENCES workflow_runs(run_id), step_id TEXT NOT NULL,
 fingerprint TEXT NOT NULL, status TEXT NOT NULL, issue TEXT NOT NULL,
 evidence_json TEXT NOT NULL, result_json TEXT NOT NULL,
 agent_id TEXT REFERENCES agents(agent_id), thread_id TEXT,
 attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(run_id,fingerprint)
);
CREATE INDEX recovery_task ON workflow_recoveries(task_id,created_at);
""", 11: """
CREATE TABLE recovery_incidents (
 incident_id TEXT PRIMARY KEY, task_id TEXT REFERENCES tasks(task_id),
 run_id TEXT REFERENCES workflow_runs(run_id), operation_id TEXT REFERENCES workspace_merges(operation_id),
 step_id TEXT NOT NULL, fingerprint TEXT NOT NULL, status TEXT NOT NULL, issue TEXT NOT NULL,
 evidence_json TEXT NOT NULL, result_json TEXT NOT NULL,
 agent_id TEXT REFERENCES agents(agent_id), thread_id TEXT,
 attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(run_id,fingerprint), UNIQUE(operation_id,fingerprint)
);
INSERT INTO recovery_incidents (incident_id,task_id,run_id,step_id,fingerprint,status,issue,evidence_json,result_json,agent_id,thread_id,attempts,created_at,updated_at)
 SELECT incident_id,task_id,run_id,step_id,fingerprint,status,issue,evidence_json,result_json,agent_id,thread_id,attempts,created_at,updated_at FROM workflow_recoveries;
DROP TABLE workflow_recoveries;
ALTER TABLE recovery_incidents RENAME TO workflow_recoveries;
CREATE INDEX recovery_task ON workflow_recoveries(task_id,created_at);
CREATE INDEX recovery_merge ON workflow_recoveries(operation_id,created_at);
CREATE TABLE recovery_attempts (
 incident_id TEXT NOT NULL REFERENCES workflow_recoveries(incident_id),
 attempt INTEGER NOT NULL, status TEXT NOT NULL, action TEXT NOT NULL,
 report TEXT NOT NULL DEFAULT '', agent_id TEXT, thread_id TEXT,
 started_at TEXT NOT NULL, finished_at TEXT,
 PRIMARY KEY(incident_id,attempt)
);
""", 12: """
CREATE UNIQUE INDEX recovery_preparation_identity ON workflow_recoveries(task_id,fingerprint)
 WHERE run_id IS NULL AND operation_id IS NULL;
CREATE TABLE recovery_retry_requests (
 request_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES workflow_recoveries(incident_id),
 task_id TEXT REFERENCES tasks(task_id), operation_id TEXT,
 status TEXT NOT NULL DEFAULT 'accepted', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
""", 13: """
CREATE TABLE feedback (
 feedback_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, fingerprint TEXT NOT NULL,
 situation TEXT NOT NULL, improvements TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'submitted',
 context_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 analysis_task_id TEXT REFERENCES tasks(task_id), implementation_task_id TEXT REFERENCES tasks(task_id)
);
CREATE TABLE feedback_evidence (
 feedback_id TEXT NOT NULL REFERENCES feedback(feedback_id), kind TEXT NOT NULL,
 media_type TEXT NOT NULL, contents BLOB NOT NULL, PRIMARY KEY(feedback_id,kind)
);
CREATE INDEX feedback_created ON feedback(created_at DESC);
""", 14: """
ALTER TABLE feedback ADD COLUMN revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE feedback ADD COLUMN analysis_json TEXT;
ALTER TABLE feedback ADD COLUMN error TEXT;
CREATE TABLE feedback_revisions (
 feedback_id TEXT NOT NULL REFERENCES feedback(feedback_id), revision INTEGER NOT NULL,
 kind TEXT NOT NULL, contents_json TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(feedback_id,revision)
);
CREATE TABLE feedback_actions (
 request_id TEXT PRIMARY KEY, feedback_id TEXT NOT NULL REFERENCES feedback(feedback_id),
 fingerprint TEXT NOT NULL, created_at TEXT NOT NULL
);
""", 15: """
ALTER TABLE feedback ADD COLUMN approved_json TEXT;
ALTER TABLE feedback ADD COLUMN implementation_request_json TEXT;
ALTER TABLE feedback ADD COLUMN completed_at TEXT;
""", 16: """
ALTER TABLE workspace_merges ADD COLUMN archive_after_merge INTEGER NOT NULL DEFAULT 0;
ALTER TABLE workspace_merges ADD COLUMN cleanup_status TEXT;
ALTER TABLE workspace_merges ADD COLUMN cleanup_error TEXT;
""", 17: """
CREATE TABLE agent_profiles (
  name TEXT PRIMARY KEY,
  provider TEXT NOT NULL,
  config_json TEXT NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('seed','user')),
  seed_config_json TEXT,
  seed_hash TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE TABLE agent_profile_revisions (
  name TEXT NOT NULL,
  version INTEGER NOT NULL,
  config_json TEXT NOT NULL,
  source TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (name, version)
);
""", 18: """
CREATE TABLE workflow_defs (
  name TEXT PRIMARY KEY,
  definition_json TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  deleted_at TEXT
);
CREATE TABLE workflow_def_revisions (
  name TEXT NOT NULL,
  version INTEGER NOT NULL,
  definition_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (name, version)
);
"""}


# Change feed: every write to these tables, from any connection or process,
# appends a row that the API turns into a scoped `data.changed` event.
# Each entry: table, column expressions for (task_id, workspace_id, agent_id),
# and an optional topic name when several tables share one client-facing scope.
_CHANGE_SOURCES = (
    ('tasks', 'task_id', 'workspace_id', None, None),
    ('step_executions', 'task_id', None, 'agent_id', None),
    ('workflow_runs', 'task_id', None, None, None),
    ('task_events', 'task_id', None, 'agent_id', None),
    ('input_requests', 'task_id', None, 'agent_id', None),
    ('task_messages', 'task_id', None, None, None),
    ('attachments', 'task_id', None, None, None),
    ('task_agents', 'task_id', None, 'agent_id', None),
    ('agents', 'task_id', None, 'agent_id', None),
    ('workflow_recoveries', 'task_id', None, 'agent_id', None),
    ('recovery_attempts', None, None, 'agent_id', None),
    ('workspaces', None, 'workspace_id', None, None),
    ('archives', None, 'workspace_id', None, None),
    ('workspace_leases', 'task_id', 'workspace_id', None, None),
    ('workspace_merges', None, 'source_workspace_id', None, None),
    ('repositories', None, None, None, None),
    ('feedback', None, None, None, None),
    ('feedback_evidence', None, None, None, 'feedback'),
    ('feedback_revisions', None, None, None, 'feedback'),
    ('feedback_actions', None, None, None, 'feedback'),
)


def _change_feed_statements(sources=_CHANGE_SOURCES):
    statements = ["""CREATE TABLE IF NOT EXISTS change_log (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, tbl TEXT NOT NULL,
 task_id TEXT, workspace_id TEXT, agent_id TEXT)"""]
    for table, task, workspace, agent, topic in sources:
        for action, row in (('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')):
            values = ', '.join(f'{row}.{column}' if column else 'NULL' for column in (task, workspace, agent))
            statements.append(
                f"CREATE TRIGGER IF NOT EXISTS change_{table}_{action.lower()} AFTER {action} ON {table} "
                f"BEGIN INSERT INTO change_log (tbl, task_id, workspace_id, agent_id) "
                f"VALUES ('{topic or table}', {values}); END")
    return statements


MIGRATIONS[19] = _change_feed_statements()

# Missions: linked tasks from one interview plan (see missions.py). Item status is
# waiting, ready, running, done or blocked; detail_json keeps the design-folder baseline.
MIGRATIONS[20] = [
    """CREATE TABLE missions (
 mission_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 title TEXT NOT NULL, brief_json TEXT NOT NULL, plan_json TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'active', idempotency_key TEXT UNIQUE,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    """CREATE TABLE mission_items (
 mission_id TEXT NOT NULL REFERENCES missions(mission_id), item_id TEXT NOT NULL,
 task_id TEXT REFERENCES tasks(task_id), kind TEXT NOT NULL, title TEXT NOT NULL,
 depends_on_json TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL,
 detail_json TEXT NOT NULL DEFAULT '{}', position INTEGER NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(mission_id, item_id))""",
    'CREATE INDEX missions_workspace ON missions(workspace_id, created_at DESC)',
    'CREATE INDEX mission_items_task ON mission_items(task_id)',
    *_change_feed_statements((('missions', None, 'workspace_id', None, None),
                              ('mission_items', 'task_id', None, None, 'missions')))[1:],
]


# Workflows the task interviewer built, keyed by their temp-<hash> name, with the
# developer's good/bad vote (see interview_workflows.py). Tasks link through
# tasks.settings_json $.workflow.
MIGRATIONS[21] = [
    """CREATE TABLE interview_workflows (
 workflow_name TEXT PRIMARY KEY, title TEXT NOT NULL, plan_title TEXT NOT NULL DEFAULT '',
 prompt TEXT NOT NULL DEFAULT '', rationale TEXT NOT NULL DEFAULT '',
 graph_json TEXT NOT NULL, profiles_json TEXT NOT NULL DEFAULT '[]', roles_json TEXT NOT NULL DEFAULT '{}',
 chain_json TEXT NOT NULL DEFAULT '[]', vote TEXT CHECK (vote IN ('good','bad')), vote_note TEXT NOT NULL DEFAULT '',
 voted_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    'CREATE INDEX interview_workflows_vote ON interview_workflows(vote, updated_at DESC)',
]


# The interview chat that produced a mission's plan, and each Change plan chat after it,
# so the request can be compared with the plan later (see missions.py interview_session).
MIGRATIONS[22] = [
    "ALTER TABLE missions ADD COLUMN interview_json TEXT NOT NULL DEFAULT '[]'",
]


# Interviewer conversations (see interviews.py): one per workspace, one per mission for
# Change plan. session_json names the provider's CLI session the next turn resumes.
MIGRATIONS[23] = [
    """CREATE TABLE interviews (
 interview_id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(workspace_id),
 mission_id TEXT REFERENCES missions(mission_id),
 status TEXT NOT NULL DEFAULT 'idle' CHECK (status IN ('idle','running')),
 messages_json TEXT NOT NULL DEFAULT '[]', plan_json TEXT, problems_json TEXT NOT NULL DEFAULT '[]',
 started_json TEXT NOT NULL DEFAULT '{}', started_mission_id TEXT, session_json TEXT,
 turn_started_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    *_change_feed_statements((('interviews', None, 'workspace_id', None, None),))[1:],
]


async def migrate(db):
    row = await (await db.execute("SELECT value FROM meta WHERE key='schema_version'")).fetchone()
    version = int(row[0]) if row else 1
    if version > VERSION:
        raise RuntimeError(f"Database schema {version} is newer than supported {VERSION}")
    for target in range(version + 1, VERSION + 1):
        await db.execute('BEGIN IMMEDIATE')
        try:
            # Trigger bodies contain semicolons, so those migrations are statement lists.
            migration = MIGRATIONS[target]
            for statement in migration if isinstance(migration, list) else migration.split(';'):
                if statement.strip():
                    await db.execute(statement)
            await db.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (str(target),))
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
