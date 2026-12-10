import { statusVariant } from './components/ui/Badge';
import { taskStatus, taskTone } from './components/TaskRow';
import type { MergeEligibility, TaskRecord, WorkspaceRecord } from './types';
import type { useWorkspaceMerge } from './useWorkspaceMerge';

export function workspaceStatusLabel(status: string) {
  const words: Record<string, string> = { merge_recovery_required: 'Merge failed', archive_failed: 'Archive failed' };
  const label = status.replaceAll('_', ' ');
  return words[status] || label.charAt(0).toUpperCase() + label.slice(1);
}
export function workspaceStatusTone(status: string) {
  if (['merge_recovery_required', 'archive_failed'].includes(status)) return 'danger' as const;
  if (status === 'archiving') return 'running' as const;
  return statusVariant(status);
}
export function dirtySummary(workspace: Pick<WorkspaceRecord, 'path'>, eligibility?: MergeEligibility) {
  const checkout = eligibility?.dirty_checkouts?.find(item => item.path === workspace.path);
  const paths = checkout?.status.split('\n').filter(line => line.trim()).map(line => line.slice(3)) || [];
  return { count: paths.length, paths, known: !!checkout };
}
export function mergeNoticeState(workspace: Pick<WorkspaceRecord, 'kind' | 'status'>, merge: Pick<ReturnType<typeof useWorkspaceMerge>, 'eligibility' | 'uncertain' | 'submitting' | 'operation' | 'error'>) {
  if (workspace.kind === 'main' || workspace.status === 'archived') return 'hidden';
  const { eligibility, operation } = merge;
  if (eligibility.error && !eligibility.data) return 'error';
  if (merge.uncertain) return 'uncertain';
  if (merge.submitting || ['accepted', 'running'].includes(operation?.state || '')) return 'busy';
  if (['failed', 'recovery_required'].includes(operation?.state || '') || workspace.status === 'merge_recovery_required' || merge.error && merge.error !== eligibility.error) return 'failed';
  if (workspace.status === 'merged' || ['merged', 'already_integrated'].includes(operation?.state || '') || eligibility.data?.already_integrated) return 'merged';
  if (eligibility.data?.eligible || eligibility.data?.can_commit) return 'eligible';
  if (eligibility.data?.blockers.length) return 'blocked';
  return 'hidden';
}
export function groupTasks(tasks: TaskRecord[]) {
  const groups: { label: string; tasks: TaskRecord[] }[] = [
    { label: 'Needs you', tasks: [] }, { label: 'Running', tasks: [] }, { label: 'History', tasks: [] },
  ];
  for (const task of tasks) groups[taskTone(task) === 'waiting' || taskStatus(task) === 'Needs attention' ? 0 : task.status === 'active' ? 1 : 2].tasks.push(task);
  return groups.filter(group => group.tasks.length);
}
