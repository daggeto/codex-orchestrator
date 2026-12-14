import type { TaskRecord, WorkspaceRecord } from '../types';
import { Button } from '../components/ui/Button';
import { useAssistantMode } from './useAssistantMode';
import { workspaceAgent } from './agents';
import { workspaceLabel } from '../workspaceLabel';

/** Opens a chat that works directly in this checkout, like the agent in a terminal. */
export function WorkspaceChatButton({ workspace, task }: { workspace?: WorkspaceRecord; task?: TaskRecord }) {
  const enabled = !!workspace && workspace.status === 'active' && workspace.available !== false;
  const ref = task?.task_id.slice(-6);
  const branch = workspace?.branch || 'main';
  const assistant = useAssistantMode(enabled ? {
    key: task ? `chat:task:${task.task_id}` : `chat:workspace:${workspace.workspace_id}`,
    title: 'Chat',
    origin: task ? { label: `Task #${ref}`, path: `/tasks/${encodeURIComponent(task.task_id)}` } : { label: workspaceLabel(workspace), path: `/workspaces/${encodeURIComponent(workspace.workspace_id)}` },
    context: [{ id: 'workspace', label: `Branch ${branch}`, prefix: 'Branch', value: branch, mono: true, title: workspace.path },
      ...(task ? [{ id: 'task', label: `Task #${ref} · ${task.title}`, title: task.task_id }] : [])],
    agent: workspaceAgent(workspace.workspace_id, task?.task_id),
    placeholder: `Ask about or change ${branch}`,
    suggestions: task ? ['Summarize what this task changed so far', 'Review the current diff for bugs'] : ['What changed on this branch?', 'Review the uncommitted changes'],
    footnote: `This chat can read, run commands and edit files in ${workspace.path}. It commits or pushes only when you ask. It waits while a task agent is working here.`,
  } : null);
  return enabled ? <Button onClick={assistant.open} title="Chat with an agent that works in this checkout">Chat</Button> : null;
}
