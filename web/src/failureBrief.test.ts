import { describe, expect, it } from 'vitest';
import type { RecoveryIncident, TaskView } from './types';
import { failureBrief, repeatedStops, shortPoints } from './failureBrief';
import { finishedBefore } from './components/TaskRail';
import { latestUpdate } from './taskSummary';

const step = (step_id: string, status: string, current = false) => ({ step_id, label: step_id[0].toUpperCase() + step_id.slice(1), role: null, agent_id: null, status, current });
function incident(id: number, values: Partial<RecoveryIncident> = {}): RecoveryIncident {
  return { incident_id: `i${id}`, step_id: 'review', status: 'needs_input', issue: 'blocked', attempts: 1, agent_id: null, current: false,
    created_at: `2026-12-22T0${9 - id}:00:00Z`, result: { decision: 'input', summary: 'The reviewer stopped. No screenshots exist.', next_action: 'Fix it.' }, ...values };
}
function view(values: Partial<TaskView> = {}): TaskView {
  return {
    task: { task_id: 't', workspace_id: 'w', title: 'T', prompt: 'P', kind: 'workflow', archived_at: null, status: 'failed', phase: 'Failed', settings: {}, created_at: '2026-12-22T00:00:00Z' },
    agents: [], workflow: { run_id: 'r', workflow_name: 'feature', status: 'failed', updated_at: '', state: {} }, steps: [], pending_input: [], attachments: [], messages: [],
    workflow_progress: { steps: [step('capture', 'completed'), step('review', 'failed', true)], agent_ids: [], other_agent_ids: [], history: [] }, ...values,
  };
}

describe('failure brief', () => {
  it('uses the saved brief and leaves continuing to the page', () => {
    const brief = failureBrief(view({ recoveries: [incident(0, { current: true, result: { decision: 'input', summary: 'Long', next_action: 'Long',
      brief: { headline: 'No screenshots', causes: [{ title: 'Playwright is missing' }], steps: [{ title: 'Install it', action: 'terminal' }, { title: 'Go on', action: 'continue' }], restart_from: 'capture' } } })] }));
    expect(brief).toMatchObject({ headline: 'No screenshots', causes: [{ title: 'Playwright is missing' }], steps: [{ title: 'Install it', action: 'terminal' }], restartFrom: 'capture' });
  });
  it('shortens incidents saved before briefs existed', () => {
    const brief = failureBrief(view({ recoveries: [incident(0, { current: true, result: { decision: 'input', summary: 'The reviewer stopped. No screenshots exist.',
      next_action: '1. Install the browser with npx playwright install. 2. Continue the workflow from Capture.' } })] }));
    expect(brief.headline).toBe('Review stopped');
    expect(brief.causes.map(cause => cause.title)).toEqual(['The reviewer stopped.', 'No screenshots exist.']);
    expect(brief.steps).toEqual([{ title: 'Install the browser with npx playwright install.' }]);
    expect(brief.restartFrom).toBe('capture');
  });
  it('explains a failure without an assessment and one paused by a usage limit', () => {
    const failure = { run_id: 'r', category: 'agent', problem: 'An agent stopped.', next_step: 'Choose Continue.', details: 'exit code 1\ntrace', progress: 'Files are kept.', reason: 'The agent stopped with an error.', reason_source: 'category' as const, implemented: true };
    expect(failureBrief(view({ failure_recovery: failure }))).toMatchObject({ note: 'Files are kept.', causes: [{ title: 'The agent stopped with an error.' }, { title: 'exit code 1' }], steps: [] });
    expect(failureBrief(view({ failure_recovery: { ...failure, category: 'limit', problem: 'Paused until 15:00.', next_step: 'It continues on its own.' } }))).toMatchObject({ headline: 'Paused until 15:00', note: 'It continues on its own.' });
  });
  it('shows failed validation checks and skips failures that existed before', () => {
    const checks = [{ status: 'failed', command: 'npm test', reason: 'One test fails' }, { status: 'failed', command: 'old', pre_existing: true }, { status: 'passed', command: 'lint' }];
    const brief = failureBrief(view({ workflow: { run_id: 'r', workflow_name: 'feature', status: 'failed', updated_at: '', state: { final_variables: { validation_stop: { checks, actions: ['Fix the test'] } } } } }));
    expect(brief.causes).toEqual([{ title: 'A check failed: npm test', detail: 'One test fails' }]);
    expect(brief.steps).toEqual([{ title: 'Fix the test' }]);
  });
  it('counts only consecutive stops at the current step', () => {
    const rows = [incident(0, { current: true }), incident(1), incident(2, { status: 'superseded' }), incident(3, { step_id: 'capture' }), incident(4)];
    expect(repeatedStops(view({ recoveries: rows }))).toBe(2);
    expect(repeatedStops(view({ recoveries: [incident(0)] }))).toBe(0);
    expect(failureBrief(view({ recoveries: rows })).note).toContain('2 times in a row');
  });
  it('keeps file names and versions inside one point', () => {
    expect(shortPoints('Edit web/src/a.ts and v1.2 first. Then run it.')).toEqual(['Edit web/src/a.ts and v1.2 first.', 'Then run it.']);
    expect(shortPoints('- One\n- **Two**')).toEqual(['One', 'Two']);
    expect(shortPoints('x '.repeat(300))[0].length).toBeLessThanOrEqual(200);
    expect(shortPoints('')).toEqual([]);
  });
});
describe('task rail and latest update', () => {
  it('folds finished steps before the current one, but never a single step', () => {
    expect(finishedBefore([step('a', 'completed'), step('b', 'completed'), step('c', 'active', true), step('d', 'completed')])).toBe(2);
    expect(finishedBefore([step('a', 'completed'), step('b', 'active', true)])).toBe(0);
    expect(finishedBefore([step('a', 'completed'), step('b', 'completed')])).toBe(2);
  });
  it('names the newest step event with the workflow label', () => {
    const run = { attempt: 1, parent_id: null, dependencies: [], agent_id: null, thread_id: null };
    expect(latestUpdate(view())).toBeUndefined();
    expect(latestUpdate(view({ steps: [
      { ...run, execution_id: '1', step_id: 'capture', status: 'completed', created_at: '2026-12-22T01:00:00Z', updated_at: '2026-12-22T02:00:00Z' },
      { ...run, execution_id: '2', step_id: 'review', status: 'active', created_at: '2026-12-22T01:30:00Z', updated_at: '2026-12-22T03:00:00Z' },
    ] }))).toEqual({ summary: 'Capture finished', time: '2026-12-22T02:00:00Z' });
  });
});
