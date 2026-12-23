export type JsonObject = Record<string, unknown>;
export interface ActivityThread {
  thread_id: string; workspace: string | null; message_preview: string; started_at: string;
}
export interface Agent {
  agent_id: string; name: string; role: string; backend: string; status: string;
  activity?: { state: 'idle' | 'working' | 'error'; threads: ActivityThread[]; error: string | null };
}
export interface Task {
  item_id: string; title: string; status: string; priority: number;
  assigned_agent: string | null; tags: string[]; history?: JsonObject[];
  created_at: string; updated_at: string; completed_at: string | null;
}
export interface TaskDetail extends Task {
  description: string; assigned_thread: string | null; workflow_id: string | null;
  parent_item: string | null; input_data: JsonObject; output_data: JsonObject;
  history: JsonObject[];
}
export interface WorkflowRun {
  run_id: string; workflow_name: string; status: string; config: JsonObject; state: JsonObject;
  created_at: string; updated_at: string; completed_at: string | null;
}
export interface Workspace {
  worktree_id: string; repo: string; path: string; branch: string; base_branch: string;
  agent_id: string | null; work_item_id: string | null; status: string;
}
export interface MonitorEvent { topic: string; source: string; payload: JsonObject; timestamp: string }
export interface Snapshot { agents: Agent[]; tasks: Task[]; runs: WorkflowRun[]; workspaces: Workspace[] }
export type Selection = { kind: 'task' | 'workspace' | 'run' | 'agent'; id: string } | null;
export type Connection = 'connecting' | 'connected' | 'disconnected' | 'reconnecting';

export interface Project { path: string; name: string; available: boolean; created_at: string; updated_at: string }
export interface Role { name: string; backend: string; provider?: string; description: string; model: string | null; reasoning_effort: string | null }
export interface JsonSchema { type?: string; title?: string; description?: string; properties?: Record<string, JsonSchema>; items?: JsonSchema; additionalProperties?: JsonSchema | boolean }
export interface ProviderInfo {
  id: string; display_name: string; available: boolean;
  capabilities: { resume_threads: boolean; fork_threads: boolean; images: boolean; reasoning_effort_levels: string[]; sandbox_modes: string[]; approval_modes: string[]; needs_port: boolean };
  models: { id: string; label: string }[]; settings_schema: JsonSchema;
  default_fallback: { provider: string; model: string } | null;
}
/** Provider-limit fallback. On a profile, null means the built-in default and `enabled: false` turns it off. */
export interface FallbackConfig { provider?: string; model?: string | null; effort?: string | null; enabled?: false }
export interface ProfileConfig {
  name: string; backend: string; description: string; system_prompt: string; model: string | null; effort: string | null;
  sandbox: string; approval_policy: string; max_threads: number; max_turn_seconds: number; max_tokens_per_turn: number | null;
  features: Record<string, boolean>; config_overrides: Record<string, unknown>; tags: string[];
  provider_options: Record<string, unknown>; claude_flags: string[]; mcp_config: string | null;
  fallback?: FallbackConfig | null;
}
export interface AgentProfile { name: string; provider: string; config: ProfileConfig; source: 'seed' | 'user'; version: number; updated_at: string; created_at: string; has_seed: boolean; diverged: boolean }
export interface ProfileRevision { version: number; source: string; created_at: string; config: ProfileConfig }
export interface WorkflowDefinition {
  name: string; description: string; steps: string[]; required_roles: string[];
  publication_policy: 'none' | 'optional' | 'required';
  /** True when the workflow's UX agent can read a design folder (design/<slug>/). */
  design_input?: boolean;
  /** True when a Claude Design step writes the design folder; the task starts from a prepared brief folder. */
  design_stage?: boolean;
  /** Internal workflows are hidden from the composer. */
  internal?: boolean;
  group?: string;
}
/** A design folder in the checkout. `error` explains why an invalid one cannot be picked. */
export interface DesignFile { path: string; label: string; name: string; screens: number; updated: string; error?: string }
/** A folder prepared for Claude Design (BRIEF.md, CONTRACT.md, INSTRUCTIONS.md). */
export interface DesignBriefFolder { path: string; label: string; name: string; designed: boolean; stage: 'brief'; updated: number }
export interface PreparedDesignFolder extends DesignBrief { files: string[]; designed: boolean }
/** Progress of a task's Claude Design step, saved in its workflow state. */
export interface ClaudeDesignState {
  status: 'starting' | 'designing' | 'idle' | 'needs_you' | 'exited' | 'waiting_desktop' | 'complete' | 'failed' | 'timed_out';
  message?: string | null; mode?: 'terminal' | 'desktop'; session_id?: string; workspace_id?: string | null;
  folder?: string; relative?: string; checkout?: string; canvas_url?: string | null; desktop_url?: string;
  activity?: string | null; artifact_calls?: number; screens?: number; runs?: number; started_at?: number; deadline?: number;
}
export type DesignReviewOption = {
  type: 'design_review'; node: string; name: string; folder: string; slug: string; error: string | null;
  screens: { id: string; title: string; file: string; state?: string | null; viewport?: number | null }[];
  canvas_url: string | null; decisions: string; session_id: string | null; workspace_id: string | null; desktop_url: string | null;
};
/** Screenshots a capture step took, attached to the next human review. */
export type ScreenshotsOption = {
  type: 'screenshots'; node: string; status: 'captured' | 'unavailable' | 'playwright_missing'; reason: string;
  commit?: string | null; url?: string | null;
  items: { file: string; path: string; screen?: string | null; state?: string | null; viewport?: string | null; theme?: string | null; width?: number | null }[];
};
export interface DesignBrief { name: string; slug: string; folder: string; exists: boolean; markdown: string; body: string }
export interface DesignMessage {
  role: 'user' | 'assistant'; content: string; error?: boolean;
  attachments?: AttachmentSubmission; files?: { attachment_id: string; filename: string }[];
}
export interface DesignInterviewReply { reply: string; brief: DesignBrief | null; design_system: { title: string; path: string } | null }
/** One step of a plan item as the server resolved it: who runs it, and whether lanes skip it. */
export interface TaskPlanStep { id: string; label: string; kind: string; profile?: string; model?: string; effort?: string; skipped?: string }
export interface TaskPlanItem {
  id: string; title?: string; kind: 'workflow' | 'chat' | 'human'; workflow?: string | null;
  temp_workflow?: GraphDefinition | null; temp_profiles?: Record<string, unknown>[];
  lanes?: { ui?: boolean | null; mode?: 'standard' | 'quick'; reason?: string } | null;
  roles?: Record<string, { model?: string; effort?: string }>; depends_on?: string[]; prompt: string;
  acceptance?: string[]; done_when?: 'manual' | 'design_folder'; design?: string; chain?: TaskPlanStep[];
}
/** A workflow the task interviewer built for a plan item, with the developer's vote (interview_workflows.py). */
export interface InterviewWorkflowRun {
  task_id: string; title: string; status: string; phase: string; created_at: string; completed_at?: string | null;
  usage: { cost_usd: number; estimated: boolean; agent_minutes: number; input_tokens: number; output_tokens: number };
}
export interface InterviewWorkflow {
  workflow_name: string; title: string; plan_title: string; prompt: string; rationale: string;
  graph: GraphDefinition; chain: TaskPlanStep[]; vote: 'good' | 'bad' | null; vote_note: string;
  voted_at?: string | null; created_at: string; tasks: InterviewWorkflowRun[];
}
export interface TaskPlan {
  brief: { title: string; goal?: string; scope?: string[]; out_of_scope?: string[]; acceptance?: string[]; assumptions?: string[]; open_questions?: string[] };
  items: TaskPlanItem[]; rationale?: string; manual_steps?: string[];
}
/** Live status of one mission item (missions.py). */
export type MissionItemStatus = 'waiting' | 'ready' | 'running' | 'done' | 'blocked';
export interface MissionItem {
  item_id: string; kind: TaskPlanItem['kind']; title: string; status: MissionItemStatus; depends_on: string[];
  task_id: string | null; waits_for: string[]; design_folder?: string; base_branch?: string; also_needs?: string[];
  error?: string; done_by?: 'person' | 'design_folder'; design?: string;
  /** The named design folder's check while the step is not done (design_files.design_status). */
  design_check?: { state: 'pending' | 'incomplete'; label: string; folder?: string; problem?: string; screens?: number };
  /** Tasks this step ran before it was replaced, oldest first. */
  replaced?: { task_id: string; at: string }[];
  task?: { task_id: string; status: string; phase: string; title: string; workspace_id: string; branch: string | null };
}
export interface Mission {
  mission_id: string; workspace_id: string; title: string; status: 'active' | 'done'; created_at: string;
  plan: TaskPlan; items: MissionItem[];
  /** The interview chat that produced the plan, then one entry per Change plan chat. */
  interview?: { kind: 'create' | 'replan'; at: string; messages: { role: 'user' | 'assistant'; content: string }[] }[];
  merge_order: { item_id: string; title: string; branch: string; workspace_id: string; merged: boolean }[];
}
/** One unfinished mission across all workspaces, for the overview (missions.py list_active). */
export interface ActiveMissionSummary {
  mission_id: string; workspace_id: string; title: string; status: 'active' | 'done'; created_at: string; updated_at: string;
  total: number; done: number; running: number; needs_you: number; blocked: number;
}
/** One row of a repository's missions (missions.py for_repository). */
export interface MissionSummary {
  mission_id: string; workspace_id: string; title: string; status: 'active' | 'done'; created_at: string; updated_at: string;
  steps: number; counts: Partial<Record<MissionItemStatus, number>>;
}
/** A task that could take over a mission step; from_item marks tasks split off from that step's tasks. */
export interface MissionCandidate {
  task_id: string; title: string; status: string; phase: string; created_at: string; branch: string | null; from_item: boolean;
}
export interface InterviewMessage extends DesignMessage { id: string; at?: string; changed_files?: string[] }
/** One interviewer conversation, kept on the server (interviews.py). A turn runs on while no page is open. */
export interface Interview {
  workspace_id: string; mission_id: string | null; status: 'idle' | 'running'; full_access: boolean;
  messages: InterviewMessage[]; plan: TaskPlan | null; problems: { path: string; message: string }[];
  /** Tasks and the mission the current plan started. */
  started: Record<string, string>; mission: string | null;
  turn_started_at: string | null; activity: string | null;
}
export interface DesignToken { name: string; value?: string | Record<string, string>; usage?: string }
export interface DesignTypeStyle { name: string; fontSize?: string; lineHeight?: string; fontWeight?: string | number; family?: string; group?: string; usage?: string }
export interface DesignSystemDoc { id: string; title: string; path: string; markdown: string }
export interface DesignSystemComponent { name: string; path: string; markdown: string; preview: boolean; preview_path?: string | null }
export interface DesignSystem {
  title: string; path: string; manifest: string | null; error?: string;
  last_change: { by?: string; at?: string; via?: string; note?: string } | null;
  summary: { text: string; principles: string[] };
  docs: DesignSystemDoc[]; components: DesignSystemComponent[];
  /** Components listed in project/inventory.md that have no guideline folder yet. */
  planned?: { name: string; summary: string }[];
  tokens: { themes?: { id: string; name?: string }[]; color?: DesignToken[]; families?: Record<string, string>; type?: DesignTypeStyle[];
    spacing?: DesignToken[]; radius?: DesignToken[]; shadow?: DesignToken[]; size?: DesignToken[] };
  counts: { colors: number; type: number; components: number; planned?: number; docs: number };
}
export interface DesignSystemTask { task_id: string; title: string; status: string; phase: string; workspace_id: string; created_at: string }
export interface DesignSystemResponse {
  design_system: DesignSystem | null; tasks: DesignSystemTask[]; available: boolean; files_available: boolean;
  preview: { workspace_id: string; branch?: string; path: string } | null;
}
export interface ChatMessage { id: string; role: 'user' | 'assistant' | 'system'; content: string }
export interface TaskSubmission {
  run_id: string; workflow: string;
  variables: { task_description: string; cwd: string; create_mr?: boolean; design_file?: string };
}

export interface RepositoryRecord {
  repository_id: string; name: string; main_path: string; available: boolean;
}
export interface WorkspaceRecord {
  workspace_id: string; repository_id: string; kind: 'main' | 'worktree'; path: string;
  branch: string; status: string; available?: boolean;
  originating_task_title?: string | null;
  archive?: { stage: string; path: string | null; error: string | null };
}
export interface TaskRecord {
  task_id: string; workspace_id: string; title: string; prompt: string; kind: 'agent' | 'workflow';
  archived_at: string | null; status: string; phase: string; last_turn?: { ok: boolean } | null; settings: Record<string, unknown>; created_at: string; updated_at?: string; completed_at?: string | null;
}
export interface OwnedAgent {
  agent_id: string; role: string; backend: string; task_id: string | null; status: string; retired_at: string | null;
  activity?: { state: string };
}
export interface DurableEvent {
  id: number; agent_id?: string; thread_id?: string; kind: string; payload: Record<string, unknown>; turn_id: string; item_id: string | null; created_at: string;
}
export interface StepExecution {
  run_id?: string; created_at?: string; updated_at?: string;
  execution_id: string; step_id: string; attempt: number; parent_id: string | null; dependencies: string[];
  agent_id: string | null; thread_id: string | null; status: string;
  /** Size of the saved output; the output itself loads on demand. */
  output_bytes?: number; output?: Record<string, unknown>;
}
export type PlanSummaryOption = { type: 'plan_summary'; node: string; label: string; summary: string };
export type ComponentMark = 'now' | 'later';
export type ComponentChoiceOption = { type: 'component_choice'; node: string; components: { name: string; mark: ComponentMark; summary: string }[] };
export interface InputRequest {
  created_at?: string; agent_id?: string | null;
  request_id: string; kind: string; prompt: string; options: unknown[];
}
export interface TaskView {
  failure_recovery?: { run_id: string | null; category: string; problem: string; next_step: string; details: string; progress: string; reason: string; reason_source: 'recorded' | 'category'; implemented: boolean } | null;
  workflow_progress?: WorkflowProgress | null;
  recoveries?: RecoveryIncident[];
  plan_approval?: import('./components/PlanApproval').PlanApprovalState | null;
  claude_design?: ClaudeDesignState | null;
  task: TaskRecord; agents: OwnedAgent[]; workflow: (Pick<WorkflowRun, 'run_id' | 'workflow_name' | 'status' | 'updated_at'> & { state?: JsonObject }) | null;
  steps: StepExecution[]; pending_input: InputRequest[];
  attachments: Attachment[]; messages: TaskMessage[];
  scope_split?: ScopeSplit | null;
}

export interface WorkflowProgress {
  steps: { step_id: string; label: string; role: string | null; agent_id: string | null; status: string; current: boolean; routes?: Record<string, string | null> }[];
  agent_ids: string[]; other_agent_ids: string[];
  history: { id: string; started_at: string; stopped_at: string | null; status: string | null; reason: string; agent_ids: string[] }[];
}

/** The short account of a stopped step (failure_brief.py). Older incidents have none. */
export interface RecoveryBrief {
  headline?: string; causes: { title: string; detail?: string }[];
  steps?: { title: string; detail?: string; action?: 'terminal' | 'assistant' | 'continue' | null }[]; restart_from?: string | null;
}
export interface RecoveryIncident {
  current?: boolean; retry_eligible?: boolean; retry_blocked_reason?: string | null; run_id?: string | null; updated_at?: string;
  operation_id?: string | null;
  incident_id: string; step_id: string; status: string; issue: string;
  attempts: number; created_at: string; agent_id: string | null;
  result: { decision: string; summary: string; next_action: string; report?: string; brief?: RecoveryBrief };
  attempt_history?: { attempt: number; status: string; action: string; report: string; agent_id?: string | null }[];
}

export interface ScopeSuggestion {
  full_request?: boolean;
  recommended?: boolean;
  id: string; title: string; disposition: 'keep' | 'separate'; workflow: string;
  reason: string; prompt: string; context: string; required_inputs: string[];
  task_id: string | null; available: boolean;
}
export interface ScopeSplit {
  options_task?: { task_id: string; status: string } | null;
  run_id: string; suggestions: ScopeSuggestion[]; error: string;
  source_path: string | null; source_branch: string | null; source_commit: string | null;
  destination_path: string | null; can_start: boolean;
}

export type MergeState = 'accepted' | 'running' | 'merged' | 'already_integrated' | 'failed' | 'recovery_required';
export interface MergeRequest {
  operation_id: string; source_branch: string; source_sha: string;
  destination_workspace_id: string; destination_path: string; destination_sha: string;
  commit_changes?: boolean; archive_after_merge?: boolean; changes?: Record<string, string>;
}
export interface MergeOperation extends Omit<MergeRequest, 'changes' | 'commit_changes' | 'archive_after_merge'> {
  archive_after_merge?: boolean | 0 | 1;
  cleanup_status?: 'pending' | 'running' | 'completed' | 'failed' | null;
  cleanup_error?: string | null;
  recoveries?: RecoveryIncident[];
  commit_changes?: boolean | 0 | 1;
  changes?: Record<string, string | { tree: string; path: string; original_sha: string }>;
  source_workspace_id: string; created_at: string; state: MergeState; resulting_sha: string | null;
  error_code: string | null; error_message: string | null; diagnostics: string | null;
  conflict_paths: string[];
  phase?: 'committing' | 'merge'; commits?: { path: string; sha: string; message: string }[];
}
export interface MergeBlocker {
  code: string; path: string | null; message: string; action: string | null; cleanup: boolean;
}
export interface MergeEligibility {
  eligible: boolean; blockers: string[]; blocker_details?: MergeBlocker[]; source_workspace_id: string;
  already_integrated?: boolean;
  dirty_checkouts?: { path: string; status: string }[];
  can_commit?: boolean; changes?: Record<string, string>;
  source_branch: string | null; source_sha: string | null;
  destination_workspace_id: string | null; destination_path: string | null; destination_sha: string | null;
  latest_operation: MergeOperation | null;
}

export interface Attachment {
  attachment_id: string; draft_id: string; task_id: string | null; filename: string;
  media_type: string; byte_count: number; width: number | null; height: number | null;
  state: 'uploading' | 'ready' | 'deleting' | 'deleted' | 'failed'; error: string | null;
}
export interface AttachmentLimits {
  enabled: boolean; files_per_message: number; max_file_bytes: number; max_task_bytes: number; draft_hours: number;
}
export interface AttachmentDraft {
  draft_id: string; state: string; expires_at: string; files: Attachment[]; limits: AttachmentLimits;
}
export interface AttachmentSubmission { draft_id?: string; attachment_ids: string[] }
export interface TaskMessage {
  created_at?: string;
  message_id: string; origin: 'initial' | 'followup' | 'input_response'; text: string;
  attachment_ids: string[]; delivery_state: string;
}

export interface GraphNode { id: string; label: string; kind: 'agent' | 'human' | 'design' | 'capture' | 'step'; step?: string; config?: { args?: Record<string, unknown>; attrs?: Record<string, unknown> }; profile: string | null; /** Absent: use the agent's fallback. null: off. */ fallback?: FallbackConfig | null; instructions: string; allowed_statuses: string[]; outputs: string[]; position?: { x?: number; y?: number }; /** Absent: use the profile's effort. */ effort?: string | null; /** Start a new conversation on every visit. */ fresh_thread?: boolean; /** Human nodes: approve on their own when this run condition holds. */ skippable_if?: string | null; /** Agent and capture nodes: skipped when the task's lanes rule this condition out. */ run_if?: 'ui' | 'standard' | null }
export interface GraphEdge { id: string; from: string; to: string; relation: 'handoff' | 'review' | 'consult'; condition: string; note: string; /** Review edges: requested-changes rounds before the person is asked (default 3). */ max_rounds?: number }
export interface GraphDefinition { settings?: Record<string, unknown>; name: string; description: string; entry: string; max_iterations: number; prepare_worktree: boolean; nodes: GraphNode[]; edges: GraphEdge[] }
export interface GraphProblem { path: string; message: string }
export interface StoredWorkflow { internal: boolean; used_by: string | null; fixed_settings: string[]; name: string; definition: GraphDefinition; version: number; updated_at: string; created_at: string; runnable: boolean; errors: GraphProblem[] }
export interface SystemWorkflow { name: string; description: string; required_roles: string[] }
export interface WorkflowMeta { step_types: { id: string; label: string; description: string }[]; statuses: string[]; relations: { id: string; label: string; description: string }[]; template_variables: string[] }
export interface NodePreview { node: string; kind: string; profile: string | null; fallback?: FallbackConfig | null; routes: Record<string, string>; message: string }
export interface BuilderMessage { role: 'user' | 'assistant'; content: string; proposal?: BuilderProposal | null; problems?: GraphProblem[]; applied?: boolean; error?: boolean }
export interface BuilderProposal { profile?: ProfileConfig; workflow?: GraphDefinition; profiles?: ProfileConfig[] }
export interface BuilderReply { reply: string; proposal: BuilderProposal | null; problems: GraphProblem[] }

export interface PullRequestChecks { state: 'success' | 'failure' | 'pending' | 'none'; passed: number; failed: number; pending: number }
export interface PullRequest {
  number: number; title: string; url: string; head: string; base: string; head_sha: string;
  draft: boolean; labels: string[]; brief: boolean; checks: PullRequestChecks;
  review: 'approved' | 'changes_requested' | 'review_required' | null; mergeable: string | null;
  author: string | null; updated_at: string | null; cross_repository: boolean;
  vercel: { preview_url: string | null; inspect_url: string | null; state: string | null } | null;
  workspace_id: string | null; task_id: string | null; task_status: string | null;
}
export interface PullRequestList { available: boolean; reason?: string; repository?: string; pull_requests: PullRequest[] }
export interface BranchInfo { name: string; local: boolean; remote: boolean; updated_at: string; workspace_id: string | null }
export interface BranchList { current: string; default: string; branches: BranchInfo[] }
export interface GitHubPrSelection { number: number; brief: boolean }
export interface TaskPreset {
  /** Prefilled, editable prompt; never overwrites a stored draft. */
  prompt?: string; workflow?: string; branch?: string; checkout?: 'new' | 'existing';
  githubPr?: GitHubPrSelection; draftKey?: string; publish?: boolean;
}

export interface ReviewMessage { role: 'developer' | 'assistant'; text: string; at: string; revision?: number }
export interface ReviewState {
  type: 'review_state'; id: string; step: { id: string; label: string };
  author: { step: string; label: string; role: string }; context: string; instructions: string;
  summary: string; other_summaries: { id: string; label: string; role: string; summary: string }[];
  questions: { id: string; text: string }[]; answers: Record<string, string>;
  revision: number; revisions: { revision: number; author: string; markdown: string; outputs: Record<string, unknown> }[];
  messages: ReviewMessage[]; status: 'waiting' | 'replying'; error?: string | null;
  actions: Record<string, unknown>; supporting: { id: string; label: string; role: string; markdown: string }[];
}

export interface InstanceService { name: string; port: number; container_port: number; url: string; primary: boolean }
export interface InstanceFailure { kind: string; message: string; log_tail: string }
export interface DevSetupState { state: 'missing' | 'checking' | 'invalid' | 'ready' | 'unchecked'; path: string; reason?: string }
export interface DockerState { state: 'checking' | 'available' | 'unavailable'; reason?: string }
export interface InstanceStatus {
  runner?: 'docker'; state: 'stopped' | 'building' | 'starting' | 'running' | 'failed';
  url?: string; data_dir?: string; log_path?: string; services?: InstanceService[]; failure?: InstanceFailure;
  health?: { service: string; path: string; timeout_seconds: number }; setup?: DevSetupState; docker?: DockerState;
}
export interface DevSetupListing { root: string; files: { path: string; size: number }[]; setup: DevSetupState }
export interface DevSetupFile { path: string; content: string; exists?: boolean; changed?: boolean }
export interface DevSetupSaveResult { saved: boolean; validation: { ok: boolean; errors: string; unavailable: boolean } | null }
export interface DevSetupReply { reply: string; files?: DevSetupFile[]; problems: { path: string; message: string }[]; warnings: string[]; log_included: boolean }
export interface DevSetupMessage { role: 'user' | 'assistant'; content: string; files?: DevSetupFile[]; problems?: { path: string; message: string }[]; warnings?: string[]; applied?: boolean; error?: boolean; logIncluded?: boolean }
