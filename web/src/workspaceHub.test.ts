import { describe, expect, it } from 'vitest';
import { dirtySummary, groupTasks, mergeNoticeState, workspaceStatusLabel, workspaceStatusTone } from './workspaceHub';
import type { MergeEligibility, TaskRecord } from './types';
import type { useWorkspaceMerge } from './useWorkspaceMerge';

const eligibility: MergeEligibility = { eligible: true, blockers: [], source_workspace_id: 'worktree', source_branch: 'branch', source_sha: 'sha', destination_workspace_id: 'main', destination_path: '/main', destination_sha: 'main-sha', latest_operation: null };
function merge(overrides: Partial<Parameters<typeof mergeNoticeState>[1]> = {}) {
  return { eligibility: { data: eligibility, error: '' }, uncertain: false, submitting: false, error: '', ...overrides } as ReturnType<typeof useWorkspaceMerge>;
}
const worktree = { kind: 'worktree', status: 'active' } as const;
describe('workspace status words', () => {
  it.each([['active', 'Active'], ['merge_recovery_required', 'Merge failed'], ['archive_failed', 'Archive failed'], ['custom_state', 'Custom state']])('%s → %s', (status, word) => expect(workspaceStatusLabel(status)).toBe(word));
  it('uses danger for workspace-specific failures', () => {
    expect(workspaceStatusTone('merge_recovery_required')).toBe('danger');
    expect(workspaceStatusTone('archive_failed')).toBe('danger');
    expect(workspaceStatusTone('archiving')).toBe('running');
  });
});
it('groups attention before running and preserves server order', () => {
  const tasks = [
    { task_id: 'ready', status: 'active', phase: 'Ready for your next message' },
    { task_id: 'broken', status: 'active', last_turn: { ok: false } },
    { task_id: 'waiting', status: 'waiting_input' },
    { task_id: 'working', status: 'active' },
    { task_id: 'failed', status: 'failed' },
  ] as TaskRecord[];
  expect(groupTasks(tasks).map(group => [group.label, group.tasks.map(task => task.task_id)])).toEqual([
    ['Needs you', ['broken', 'waiting']], ['Running', ['ready', 'working']], ['History', ['failed']],
  ]);
  expect(groupTasks([])).toEqual([]);
});
it('counts only the exact source checkout and preserves porcelain path text', () => {
  expect(dirtySummary({ path: '/source' }, { ...eligibility, dirty_checkouts: [{ path: '/main', status: ' M other' }, { path: '/source', status: ' M one\n?? two words\nR  old -> new\n' }] })).toEqual({ known: true, count: 3, paths: ['one', 'two words', 'old -> new'] });
});
describe('one merge notice with explicit precedence', () => {
  it('hides merge on main and archived worktrees', () => {
    expect(mergeNoticeState({ ...worktree, kind: 'main' }, merge())).toBe('hidden');
    expect(mergeNoticeState({ ...worktree, status: 'archived' }, merge({ uncertain: true }))).toBe('hidden');
  });
  it('shows uncertainty before failed status and eligibility', () => {
    expect(mergeNoticeState({ ...worktree, status: 'merge_recovery_required' }, merge({ uncertain: true }))).toBe('uncertain');
    expect(mergeNoticeState(worktree, merge({ submitting: true }))).toBe('busy');
    expect(mergeNoticeState({ ...worktree, status: 'merge_recovery_required' }, merge())).toBe('failed');
    expect(mergeNoticeState(worktree, merge())).toBe('eligible');
  });
  it('shows a completed result before an eligible snapshot', () => expect(mergeNoticeState({ ...worktree, status: 'merged' }, merge())).toBe('merged'));
  it('shows eligibility failure before uncertainty only when there is no data', () => {
    expect(mergeNoticeState(worktree, merge({ uncertain: true, eligibility: { error: 'Offline' } as ReturnType<typeof useWorkspaceMerge>['eligibility'] }))).toBe('error');
  });
});
