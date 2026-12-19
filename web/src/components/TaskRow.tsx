import { CircleAlert, CircleCheck, CircleMinus, CircleQuestionMark, LoaderCircle } from 'lucide-react';
import { SidebarMenuButton } from './ui/primitives/sidebar';
import { Link } from 'react-router';
import type { TaskRecord, TaskView } from '../types';
import { Badge } from './ui/Badge';
import type { BadgeStatus } from './ui/Badge';
export function taskStatus(task: Pick<TaskRecord, 'status' | 'phase' | 'last_turn'>) {
  if (task.status === 'failed') return 'Failed';
  if (task.status === 'active' && task.last_turn?.ok === false) return 'Needs attention';
  if (task.status === 'waiting_input') return ['Plan approval needed', 'Approval needed'].includes(task.phase) ? 'Waiting for your approval' : 'Waiting for me';
  if (task.status === 'completed') return 'Finished';
  if (task.status === 'active') return task.phase === 'Ready for your next message' ? 'Ready' : 'Working';
  const label = task.status.replaceAll('_', ' ');
  return label.charAt(0).toUpperCase() + label.slice(1);
}
/** The mission a task belongs to, when it was started as a mission item (missions.py). */
export function missionOf(task: Pick<TaskRecord, 'settings'>) {
  const mission = task.settings?.mission as { id?: unknown; title?: unknown } | undefined;
  return mission && typeof mission.id === 'string' ? { id: mission.id, title: typeof mission.title === 'string' ? mission.title : 'Mission' } : null;
}
export function problemStatus(label: string) { return label === 'Failed' || label === 'Needs attention'; }
export function viewStatus(view: TaskView) {
  return view.task.status === 'waiting_input' && ['review', 'approval'].includes(view.pending_input[0]?.kind)
    ? 'Waiting for your approval' : taskStatus(view.task);
}
/** The status tone a task shows in rows, badges and icons. */
export function taskTone(task: Pick<TaskRecord, 'status' | 'phase' | 'last_turn'>): BadgeStatus {
  const label = taskStatus(task);
  if (problemStatus(label)) return 'danger';
  if (task.status === 'waiting_input') return 'waiting';
  if (task.status === 'completed') return 'done';
  if (task.status === 'active') return label === 'Ready' ? 'idle' : 'running';
  return 'idle';
}
const toneIcons = { danger: CircleAlert, waiting: CircleQuestionMark, done: CircleCheck, running: LoaderCircle, idle: CircleMinus };
export function TaskRow({ task, workspace, selected = false, compact = false, time }: { task: TaskRecord; workspace?: string; selected?: boolean; compact?: boolean; time?: { label: string; iso: string } }) {
  const label = taskStatus(task);
  const tone = taskTone(task);
  const Icon = task.status === 'active' && label === 'Ready' ? CircleCheck : toneIcons[tone];
  const status = `${label}${task.archived_at ? ' · Archived' : ''}`;
  const mission = missionOf(task);
  const children = <>
    <span className={`status-symbol is-${tone} ${problemStatus(label) ? 'failed' : task.status} ${label === 'Working' ? 'working' : ''}`} aria-hidden="true"><Icon /></span>
    <span className="task-row-copy"><span className="task-row-title">{task.title}</span>{compact && task.status === 'waiting_input' && <small>{label}</small>}{!compact && <small>{workspace || task.kind}{mission && <> · <span className="task-row-mission">{mission.title}</span></>}</small>}</span>
    {compact ? <span className="task-row-status">{status}</span> : <Badge className="task-row-status" variant={tone} icon={false}>{status}</Badge>}
    {!compact && time && <time className="task-row-time" dateTime={time.iso}>{time.label}</time>}
  </>;
  const className = `task-row ${selected ? 'selected' : ''}`;
  const props = { className, 'aria-current': selected ? 'page' as const : undefined, title: `${task.title} · ${workspace || ''}${mission ? ` · Mission: ${mission.title}` : ''} · ${label}` };
  const link = <Link to={`/tasks/${encodeURIComponent(task.task_id)}`} />;
  return compact ? <SidebarMenuButton render={link} isActive={selected} {...props}>{children}</SidebarMenuButton> : <Link to={`/tasks/${encodeURIComponent(task.task_id)}`} {...props}>{children}</Link>;
}
