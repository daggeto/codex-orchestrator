import type { AssistantMode } from './types';
import type { TaskRecord, WorkspaceRecord } from '../types';
import { useAssistantMode } from './useAssistantMode';
import { workspaceAgent } from './agents';
import { workspaceChatUnavailableReason } from './navigation';
import { workspaceLabel } from '../workspaceLabel';

export function workspaceChatMode(workspace: WorkspaceRecord): AssistantMode {
  const branch = workspace.branch || 'main';
  return {
    key: `chat:workspace:${workspace.workspace_id}`, title: 'General chat', primary: true, general: true, defaultModel: true, folder: workspace,
    origin: { label: workspaceLabel(workspace), path: `/workspaces/${encodeURIComponent(workspace.workspace_id)}` },
    context: [{ id: 'workspace', label: `Branch ${branch}`, prefix: 'Branch', value: branch, mono: true, title: workspace.path }],
    agent: workspaceAgent(workspace.workspace_id), placeholder: `Ask about or change ${branch}`,
    suggestions: ['What changed on this branch?', 'Review the uncommitted changes'],
    footnote: `This chat can read, run commands and edit files in ${workspace.path}. It commits or pushes only when you ask. It waits while a task agent is working here.`,
  };
}
export function useGeneralChat(workspace?: WorkspaceRecord | null) {
  useAssistantMode(workspace?.status === 'active' && workspace.available !== false ? workspaceChatMode(workspace) : null);
}
export function useTaskChat(workspace?: WorkspaceRecord, task?: TaskRecord, workspaceLoading = false) {
  const unavailableReason = workspaceChatUnavailableReason(workspace, workspaceLoading);
  useAssistantMode(task ? {
    ...(workspace ? workspaceChatMode(workspace) : {}), primary: true, folder: workspace ?? null, folderError: !workspace && !workspaceLoading ? unavailableReason : undefined, unavailableReason, key: `chat:task:${task.task_id}`, title: 'Task chat', general: false, defaultModel: false,
    origin: { label: `Task #${task.task_id.slice(-6)}`, path: `/tasks/${encodeURIComponent(task.task_id)}` },
    context: [...(workspace ? workspaceChatMode(workspace).context : []), { id: 'task', label: `Task #${task.task_id.slice(-6)} · ${task.title}`, title: task.task_id }],
    agent: workspaceAgent(task.workspace_id, task.task_id), suggestions: ['Summarize what this task changed so far', 'Review the current diff for bugs'],
  } : null);
}
