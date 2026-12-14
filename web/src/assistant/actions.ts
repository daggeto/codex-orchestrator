import type { TaskRecord, WorkspaceRecord } from '../types';
export function buildFixTaskPayload(task: TaskRecord, workspace: WorkspaceRecord | undefined, findings: string) {
  const worktree = workspace?.kind === 'worktree';
  return { workspace_id: task.workspace_id, kind: 'workflow', isolation: worktree ? 'always' : 'auto',
    prompt: `Fix Task #${task.task_id.slice(-6)}: ${task.title}\n\nFindings from the investigation:\n${findings}\n\nOriginal request:\n${task.prompt.slice(0, 4000)}`,
    settings: { workflow: 'small-change', variables: { create_mr: false }, ...(worktree ? { checkout: 'existing', base_branch: workspace.branch } : {}) } };
}
