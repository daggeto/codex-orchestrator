import { describe, expect, it } from 'vitest';
import type { TaskView } from './types';
import { recommendedScope, workflowLabel, requiredAction, stagePhrase, taskActivity } from './taskSummary';

function view(): TaskView {
  return {
    task: { task_id: 'task', workspace_id: 'workspace', title: 'Task', prompt: 'Request', kind: 'workflow', archived_at: null, status: 'completed', phase: 'Completed', settings: {}, created_at: '2026-11-22T10:00:00Z', completed_at: '2026-11-22T12:00:00Z' },
    agents: [{ agent_id: 'agent', task_id: 'task', role: 'implementer', backend: 'codex', status: 'idle', retired_at: null }],
    workflow: null, steps: [], pending_input: [], attachments: [], messages: [],
    recoveries: [{ incident_id: 'incident', step_id: 'implement', status: 'needs_input', issue: 'earlier problem', attempts: 1, created_at: '2026-11-22T10:00:00Z', agent_id: 'agent', current: false, retry_eligible: false, result: { decision: 'input', summary: 'Earlier failure', next_action: 'Review' } }],
  };
}
describe('required action', () => {
  it('does not turn historical input incidents into obligations', () => {
    expect(requiredAction(view())).toEqual({ line: 'Completed.', next: 'Nothing is needed from you.', cause: undefined, primary: undefined });
  });
  it('prioritizes questions, then plan approval, then authoritative current recovery', () => {
    const data = view();
    data.recoveries![0].current = true;
    data.plan_approval = { id: 'plan', revision: 2, status: 'waiting', author: 'planner', markdown: 'Plan', targets: {}, messages: [], revisions: [] };
    data.pending_input = [{ request_id: 'input', agent_id: 'agent', kind: 'backend_input', prompt: 'Questions', options: [{ id: 'one' }, { id: 'two' }] }];
    expect(requiredAction(data).line).toBe('Implementer asked 2 questions.');
    expect(requiredAction(data).primary?.targetId).toBe('task-input');
    data.pending_input = [];
    expect(requiredAction(data).line).toBe('Planner prepared plan revision 2 for your approval.');
    data.plan_approval.status = 'approved';
    expect(requiredAction(data).primary?.targetId).toBe('task-recovery');
    expect(requiredAction(data, { stale: true }).primary).toBeUndefined();
  });
  it('names stopped, archived and failed-agent actions', () => {
    const data = view();
    data.task.status = 'failed';
    data.workflow = { run_id: 'run', workflow_name: 'feature', status: 'failed', updated_at: '2026-11-22T12:00:00Z', state: {} };
    data.failure_recovery = { run_id: 'run', category: 'agent', problem: 'Agent failed', details: 'Cause', progress: 'Saved', reason: 'Recorded reason', reason_source: 'recorded', implemented: false, next_step: 'Continue' };
    expect(requiredAction(data).primary).toEqual({ label: 'Review continuation', targetId: 'continue-run', action: undefined });
    data.scope_split = { run_id: 'run', suggestions: [], error: '', source_path: null, source_branch: null, source_commit: null, destination_path: null, can_start: false };
    expect(requiredAction(data).primary?.label).toBe('Review scope options');
    data.task.archived_at = 'now';
    expect(requiredAction(data).cause?.fix).toContain('Restore this task');
    data.task.archived_at = null;
    data.task.kind = 'agent';
    expect(requiredAction(data).line).toContain('No recovery action is available for a failed agent task.');
  });
  it('keeps paused continuation available when scope data has no failure recovery', () => {
    const data = view(); data.task.status = 'active';
    data.workflow = { run_id: 'run', workflow_name: 'feature', status: 'paused', updated_at: '2026-11-22T12:00:00Z', state: {} };
    data.scope_split = { run_id: 'run', suggestions: [], error: '', source_path: null, source_branch: null, source_commit: null, destination_path: null, can_start: false };
    expect(requiredAction(data).primary).toEqual({ label: 'Review continuation', targetId: 'continue-run', action: undefined });
  });
  it('explains why continuation is absent when there is no saved run', () => {
    const data = view(); data.task.status = 'failed';
    data.failure_recovery = { run_id: null, category: 'preparation', problem: 'Preparation failed', details: 'Cause', progress: 'Saved', reason: 'Recorded reason', reason_source: 'recorded', implemented: false, next_step: 'Review' };
    expect(requiredAction(data).primary).toBeUndefined();
    expect(requiredAction(data).next).toContain('No saved stopped workflow is available to continue.');
  });
  it('passes failure reason and retained progress to the header', () => {
    const data = view(); data.task.status = 'failed';
    data.failure_recovery = { run_id: null, category: 'validation', problem: 'Checks stopped', details: 'Raw cause',
      next_step: 'Review checks', progress: 'Planning retained', reason: 'A required check could not run.', reason_source: 'category', implemented: false };
    expect(requiredAction(data)).toMatchObject({ reason: 'A required check could not run.', progress: 'Planning retained' });
    data.task.archived_at = 'now';
    expect(requiredAction(data)).toMatchObject({ reason: 'A required check could not run.', primary: { label: 'Restore task', action: 'restore' } });
  });
  it('names the recommended scope action for startable, unavailable and created options', () => {
    const data = view(); data.task.status = 'failed';
    data.failure_recovery = { run_id: 'run', category: 'scope', problem: 'Scope stopped', details: 'Raw gate',
      next_step: 'Review scope', progress: 'Planning retained', reason: 'UI planning is needed.', reason_source: 'recorded', implemented: false };
    const item = { id: 'full', title: 'Full request', disposition: 'separate' as const, workflow: 'feature',
      reason: 'Broader planning', prompt: 'Request', context: '', required_inputs: [], task_id: null as string | null, available: true, recommended: true };
    data.scope_split = { run_id: 'run', suggestions: [item], error: '', source_path: null, source_branch: null,
      source_commit: null, destination_path: '/main', can_start: true };
    expect(workflowLabel('small-change')).toBe('Small change');
    expect(recommendedScope(data)).toMatchObject({ startable: true, created: false });
    expect(requiredAction(data).next).toBe('Next: start the full request as a new Feature task.');
    data.scope_split.can_start = false;
    expect(requiredAction(data).next).toBe('Next: review the scope options below.');
    data.scope_split.can_start = true; item.available = false;
    expect(recommendedScope(data).startable).toBe(false);
    item.available = true; data.task.archived_at = 'now';
    expect(recommendedScope(data).startable).toBe(false);
    data.task.archived_at = null; item.task_id = 'new-task';
    expect(requiredAction(data).next).toBe('Next: open the new Feature task to follow its progress.');
    expect(recommendedScope(data)).toMatchObject({ startable: false, created: true });
    data.scope_split.suggestions = [];
    expect(requiredAction(data).next).toBe('Next: review the scope options below.');
  });
  it('distinguishes ready, queued, working and cancelled tasks', () => {
    const data = view(); data.task.kind = 'agent'; data.task.status = 'active';
    data.task.phase = 'Ready for your next message';
    expect(requiredAction(data).primary?.targetId).toBe('task-reply');
    data.task.phase = 'Agent running';
    expect(requiredAction(data).line).toContain('is working on this stage.');
    data.task.status = 'queued'; expect(requiredAction(data).line).toContain('Queued.');
    data.task.status = 'cancelled'; expect(requiredAction(data).line).toBe('Cancelled. Saved work is kept.');
  });
  it('names review routes without guessing a target and uses approval activity wording', () => {
    const data = view(); data.task.status = 'waiting_input';
    data.pending_input = [{ request_id: 'review', kind: 'review', agent_id: 'agent', prompt: 'Plan', options: [], created_at: '2026-11-22T10:05:00Z' }];
    data.workflow_progress = { steps: [{ step_id: 'review', label: 'Plan approval', role: null, agent_id: null, status: 'waiting_input', current: true, routes: { approved: 'Build', changes_requested: 'Planning' } }], agent_ids: [], other_agent_ids: [], history: [] };
    expect(requiredAction(data).primary?.label).toBe('Review plan');
    expect(requiredAction(data).next).toBe('Next: approve to start Build, or request changes to send it back to Planning.');
    expect(taskActivity(data).map(row => row.summary)).toContain('Implementer requested your approval');
    data.workflow_progress.steps[0].routes = { approved: null };
    expect(requiredAction(data).next).toContain('approve to finish the workflow');
    data.pending_input[0].kind = 'approval';
    expect(requiredAction(data).primary?.label).toBe('Review request');
  });
  it('names graph preparers from summaries, then the revision route, without requiring an agent id', () => {
    const data = view(); data.task.status = 'waiting_input';
    data.pending_input = [{ request_id: 'review', kind: 'review', prompt: 'Plan', options: [
      { type: 'plan_summary', node: 'architect', label: 'prototype architect', summary: 'A simpler page.' },
    ] }];
    data.workflow_progress = { steps: [{ step_id: 'review', label: 'Plan approval', role: null, agent_id: null, status: 'waiting_input', current: true, routes: { approved: 'Build', changes_requested: 'Planning' } }], agent_ids: [], other_agent_ids: [], history: [] };
    expect(requiredAction(data).line).toBe('Prototype architect prepared a plan for your approval.');
    data.pending_input[0].options = [];
    expect(requiredAction(data).line).toBe('Planning prepared a plan for your approval.');
    data.workflow_progress.steps[0].routes = {};
    expect(requiredAction(data).line).toBe('The agent prepared a plan for your approval.');
    data.pending_input = []; data.task.status = 'active';
    expect(requiredAction(data).line).toBe('The agent is working on this stage.');
  });
  it.each(['x'.repeat(300), 'First line\nFull cause'])('keeps full incident causes and supplies a nonempty fix', issue => {
    const data = view();
    Object.assign(data.recoveries![0], { current: true, issue, result: { summary: 'Stopped.', next_action: '  ' } });
    const action = requiredAction(data);
    expect(action.line).toBe('Stopped.');
    expect(action.cause?.line).toBe(issue.split('\n')[0].slice(0, 240));
    expect(action.cause?.full).toBe(issue);
    expect(action.cause?.fix).toBe('Review the recovery details and choose how to continue.');
    expect(action.primary?.targetId).toBe('task-recovery');
  });
  it('only adds missing terminal punctuation for failure and incident copy', () => {
    const data = view(); data.task.status = 'failed'; data.task.archived_at = 'now';
    data.failure_recovery = { run_id: null, category: 'agent', problem: 'Setup failed.', details: 'Cause', progress: 'Saved', reason: 'Recorded reason', reason_source: 'recorded', implemented: false, next_step: 'Fix setup' };
    expect(requiredAction(data).line).toBe('Setup failed.');
    data.task.archived_at = null;
    expect(requiredAction(data).line).toBe('Setup failed.');
    data.failure_recovery.problem = 'setup failed';
    expect(requiredAction(data).line).toBe('Setup failed.');
    Object.assign(data.recoveries![0], { current: true, result: { summary: 'Try again?', next_action: 'Review' } });
    expect(requiredAction(data).line).toBe('Try again?');
    data.recoveries![0].result.summary = 'Needs review';
    expect(requiredAction(data).line).toBe('Needs review.');
    data.recoveries![0].issue = 'Short cause';
    expect(requiredAction(data).cause?.full).toBeUndefined();
  });
  it('bounds recorded causes and retains the complete detail for disclosure', () => {
    const data = view(); data.task.status = 'failed';
    data.failure_recovery = { run_id: null, category: 'agent', problem: 'Failed', details: 'x'.repeat(300) + '\nMore detail', progress: 'Saved', reason: 'Recorded reason', reason_source: 'recorded', implemented: false, next_step: 'Fix setup' };
    expect(requiredAction(data).cause?.line).toHaveLength(240);
    expect(requiredAction(data).cause?.full).toBe(data.failure_recovery.details);
    expect(requiredAction(data).cause?.fix).toBe('Fix setup');
  });
  it('only names an active stage for nonterminal tasks', () => {
    const data = view();
    data.workflow_progress = { steps: [{ step_id: 'implement', label: 'Implement', role: 'implementer', agent_id: 'agent', status: 'active', current: true }], agent_ids: ['agent'], other_agent_ids: [], history: [] };
    expect(stagePhrase(data.workflow_progress, data.task)).toBe('');
    data.task.status = 'active'; expect(stagePhrase(data.workflow_progress, data.task)).toBe('Stage 1 of 1 · Implement');
  });
});
describe('significant activity', () => {
  it('orders recorded sources and groups same-step outcomes without hiding failure', () => {
    const data = view();
    data.steps = [
      { execution_id: 'first', step_id: 'implement', attempt: 1, parent_id: null, dependencies: [], agent_id: 'agent', thread_id: null, status: 'failed', output: {}, created_at: '2026-11-22T10:01:00Z', updated_at: '2026-11-22T10:02:00Z' },
      { execution_id: 'second', step_id: 'implement', attempt: 2, parent_id: null, dependencies: [], agent_id: 'agent', thread_id: null, status: 'completed', output: {}, created_at: '2026-11-22T10:03:00Z', updated_at: '2026-11-22T10:04:00Z' },
    ];
    const activity = taskActivity(data);
    expect(activity[0].summary).toBe('Task completed');
    expect(activity[1].summary).toContain('1 failed');
    expect(activity[1].summary).toContain('1 completed');
    expect(activity[1].summary).toContain('2 started');
    expect(activity[1].agent_id).toBe('agent');
    data.messages = [{ message_id: 'followup', origin: 'followup', text: 'Fix', attachment_ids: [], delivery_state: 'delivered', created_at: '2026-11-22T10:02:30Z' }];
    expect(taskActivity(data).filter(row => row.step_id === 'implement')).toHaveLength(2);
  });
  it('includes recovery closure, input and message events with recorded times', () => {
    const data = view(); data.recoveries![0].status = 'superseded'; data.recoveries![0].updated_at = '2026-11-22T11:00:00Z';
    data.pending_input = [{ request_id: 'input', kind: 'text', agent_id: 'agent', prompt: 'Why?', options: [], created_at: '2026-11-22T10:05:00Z' }];
    data.messages = ['initial', 'input_response', 'followup'].map((origin, i) => ({ message_id: `m${i}`, origin: origin as 'initial' | 'input_response' | 'followup', text: '', attachment_ids: [], delivery_state: 'delivered', created_at: `2026-11-22T10:0${i}:00Z` }));
    const summaries = taskActivity(data).map(row => row.summary);
    expect(summaries).toContain('Recovery superseded: earlier problem');
    expect(summaries).toContain('Implementer asked 1 question');
    expect(summaries).toContain('Task submitted');
    expect(summaries).toContain('You answered a question');
    expect(summaries).toContain('You sent a follow-up');
  });
  it('omits untimed decisions, invalid times and an interrupted outcome', () => {
    const data = view(); data.task.status = 'interrupted'; data.task.completed_at = null;
    data.recoveries = []; data.messages = [{ message_id: 'bad', origin: 'initial', text: '', attachment_ids: [], delivery_state: 'delivered', created_at: 'invalid' }];
    expect(taskActivity(data)).toEqual([]);
  });
});
