import { CircleAlert, CircleCheck, CircleMinus, CircleQuestionMark, LoaderCircle } from 'lucide-react';
import { SidebarMenuButton } from './ui/primitives/sidebar';
import { Link } from 'react-router';
import type { TaskRecord, TaskView } from '../types';
export function taskStatus(task: Pick<TaskRecord, 'status' | 'phase' | 'last_turn'>) {
  if (task.status === 'failed') return 'Failed';
  if (task.status === 'active' && task.last_turn?.ok === false) return 'Needs attention';
  if (task.status === 'waiting_input') return ['Plan approval needed', 'Approval needed'].includes(task.phase) ? 'Waiting for your approval' : 'Waiting for me';
  if (task.status === 'completed') return 'Finished';
  if (task.status === 'active') return task.phase === 'Ready for your next message' ? 'Ready' : 'Working';
  const label = task.status.replaceAll('_', ' ');
  return label.charAt(0).toUpperCase() + label.slice(1);
}
export function problemStatus(label: string) { return label === 'Failed' || label === 'Needs attention'; }
export function viewStatus(view: TaskView) {
  return view.task.status === 'waiting_input' && ['review', 'approval'].includes(view.pending_input[0]?.kind)
    ? 'Waiting for your approval' : taskStatus(view.task);
}
export function TaskRow({ task, workspace, selected = false, compact = false }: { task: TaskRecord; workspace?: string; selected?: boolean; compact?: boolean }) {
  const label = taskStatus(task);
  const Icon = task.status === 'waiting_input' ? CircleQuestionMark : problemStatus(label) ? CircleAlert : task.status === 'completed' ? CircleCheck : task.status === 'cancelled' ? CircleMinus : LoaderCircle;
  const children = <>
    <span className={`status-symbol ${problemStatus(label) ? 'failed' : task.status} ${label === 'Working' ? 'working' : ''}`} aria-hidden="true"><Icon /></span><span className="task-row-copy"><span className="task-row-title">{task.title}</span>{compact && task.status === 'waiting_input' && <small>{label}</small>}{!compact && <small>{workspace || task.kind}</small>}</span><span className="task-row-status">{label}{task.archived_at && ' · Archived'}</span>
  </>;
  const className = `task-row ${selected ? 'selected' : ''}`;
  const props = { className, 'aria-current': selected ? 'page' as const : undefined, title: `${task.title} · ${workspace || ''} · ${label}` };
  const link = <Link to={`/tasks/${encodeURIComponent(task.task_id)}`} />;
  return compact ? <SidebarMenuButton render={link} isActive={selected} {...props}>{children}</SidebarMenuButton> : <Link to={`/tasks/${encodeURIComponent(task.task_id)}`} {...props}>{children}</Link>;
}
