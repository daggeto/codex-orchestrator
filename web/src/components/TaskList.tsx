import type { ReactNode } from 'react';
import type { TaskRecord } from '../types';
import { useNavigation } from '../navigation';
import type { Navigation } from '../navigation';
/** "repository · workspace" for a task, as shown beside its title in lists. */
export function taskContextLabel(data: Navigation | null | undefined, task: TaskRecord) {
  const workspace = data?.workspaces.find(w => w.workspace_id === task.workspace_id);
  const repository = data?.repositories.find(r => r.repository_id === workspace?.repository_id);
  const workspaceLabel = workspace?.kind === 'main' ? 'Main' : workspace?.branch || workspace?.path.split('/').pop() || 'Workspace';
  return [repository?.name, workspaceLabel].filter(Boolean).join(' · ');
}
import { TaskRow } from './TaskRow';
export function TaskList({ tasks, actions }: { tasks: TaskRecord[]; actions?: (task: TaskRecord) => ReactNode }) {
  const { data } = useNavigation();
  return <ul className="task-list">{tasks.map(task => {
    const context = taskContextLabel(data, task);
    return <li key={task.task_id}><TaskRow task={task} workspace={context} />{actions?.(task)}</li>;
  })}</ul>;
}
