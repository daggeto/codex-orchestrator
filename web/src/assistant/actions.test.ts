import { describe, expect, it } from 'vitest';
import { buildFixTaskPayload } from './actions';
import type { TaskRecord, WorkspaceRecord } from '../types';
describe('fix task approval snapshot', () => {
  it('pins the existing worktree and disables publication', () => {
    const task = { task_id: 'task-123456', workspace_id: 'workspace', title: 'Broken check', prompt: 'Original request' } as TaskRecord;
    const workspace = { kind: 'worktree', branch: 'repair' } as WorkspaceRecord;
    const payload = buildFixTaskPayload(task, workspace, 'Confirmed cause');
    expect(payload.settings).toEqual({ workflow: 'small-change', variables: { create_mr: false }, checkout: 'existing', base_branch: 'repair' });
    expect(payload.isolation).toBe('always');
    expect(payload.prompt).toContain('Confirmed cause');
    expect(payload.prompt).toContain('Original request');
  });
});
