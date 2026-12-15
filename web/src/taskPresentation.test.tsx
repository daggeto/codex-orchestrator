import { WorkflowProgress, foldCompleted } from './components/WorkflowProgress';
import { PendingInput } from './components/PendingInput';
import { planSummaries } from './planSections';
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import type { TaskRecord } from './types';
import { TaskRow, taskStatus } from './components/TaskRow';
import { TaskContext } from './components/TaskContext';
import { RecoveryHistory } from './components/RecoveryHistory';
import { TaskList } from './components/TaskList';

// The operation store is browser-only; these assertions cover reading markup.
vi.mock('./useOperation', () => ({ useOperation: () => ({ current: undefined, unresolved: false, durable: true }) }));

vi.mock('./navigation', () => ({
  useNavigation: () => ({ data: {
    repositories: [{ repository_id: 'a', name: 'Alpha' }, { repository_id: 'b', name: 'Beta' }],
    workspaces: [
      { workspace_id: 'a-main', repository_id: 'a', kind: 'main' },
      { workspace_id: 'b-main', repository_id: 'b', kind: 'main' },
    ],
  } }),
}));

const task: TaskRecord = {
  task_id: 'task', workspace_id: 'a-main', title: 'Same title', prompt: 'Prompt',
  kind: 'agent', archived_at: null, status: 'active', phase: 'Turn completed with error',
  last_turn: { ok: false }, settings: {}, created_at: 'now',
};

describe('task recognition', () => {
  it.each(['Turn completed with error', 'Disconnected', 'Ready for your next message'])('uses the failed outcome regardless of phase: %s', phase => {
    const failed = { ...task, phase };
    expect(taskStatus(failed)).toBe('Needs attention');
    const row = renderToStaticMarkup(<MemoryRouter><TaskRow task={failed} /></MemoryRouter>);
    const header = renderToStaticMarkup(<MemoryRouter><TaskContext task={failed} /></MemoryRouter>);
    expect(row).toContain('Needs attention');
    const symbol = [...row.matchAll(/<span\b[^>]*class="([^"]*)"/g)]
      .map(match => match[1].split(/\s+/)).find(classes => classes.includes('status-symbol'));
    expect(symbol).toEqual(expect.arrayContaining(['status-symbol', 'failed', 'is-danger']));
    expect(header).toContain('Needs attention');
    expect(row + header).not.toContain('Working');
  });

  it('distinguishes running, ready, waiting, and terminal states', () => {
    expect(taskStatus({ ...task, phase: 'Agent running', last_turn: null })).toBe('Working');
    expect(taskStatus({ ...task, phase: 'retry in progress', last_turn: null })).toBe('Working');
    expect(taskStatus({ ...task, status: 'queued' })).toBe('Queued');
    expect(taskStatus({ ...task, phase: 'Ready for your next message', last_turn: { ok: true } })).toBe('Ready');
    expect(taskStatus({ ...task, status: 'waiting_input' })).toBe('Waiting for me');
    expect(taskStatus({ ...task, status: 'completed' })).toBe('Finished');
    expect(taskStatus({ ...task, status: 'failed' })).toBe('Failed');
  });

  it.each([null, 'now'])('identifies repositories beside identical Main tasks, archived_at=%s', archived_at => {
    const tasks = [task, { ...task, task_id: 'other', workspace_id: 'b-main' }].map(t => ({ ...t, archived_at }));
    const markup = renderToStaticMarkup(<MemoryRouter><TaskList tasks={tasks} actions={() => <button>Restore</button>} /></MemoryRouter>);
    expect(markup).toContain('<small>Alpha · Main</small>');
    expect(markup).toContain('<small>Beta · Main</small>');
    expect(markup.match(/Restore/g)).toHaveLength(2);
  });
});

describe('recorded recovery labels', () => {
  it.each([
    ['needs_input', 'needed input'],
    ['recovered', 'recovered'],
    ['superseded', 'superseded'],
    ['awaiting_approval', 'plan ready for approval'],
    ['repair_applied', 'review pending'],
    ['replanning', 'refreshing plan'],
    ['assessed', 'assessment complete'],
  ])('keeps %s provenance without turning it into a current instruction', (status, label) => {
    const html = renderToStaticMarkup(<MemoryRouter><RecoveryHistory taskStatus="completed" incidents={[{
      incident_id: 'incident', step_id: 'implement', status, issue: 'Problem', attempts: 1,
      created_at: '2026-11-22T10:00:00Z', agent_id: null, current: false, retry_eligible: false,
      result: { decision: 'input', summary: 'Saved report', next_action: 'Saved recommendation' },
    }]} /></MemoryRouter>);
    expect(html).toContain(`Earlier incident · Problem · ${label} at implement`);
    expect(html).not.toContain('Needs your input');
    expect(html).not.toContain('Retry recovery');
  });
});

describe('approval presentation', () => {
  it('uses the same approval vocabulary in task rows and the status block', () => {
    const waiting = { ...task, status: 'waiting_input', phase: 'Approval needed' };
    expect(taskStatus(waiting)).toBe('Waiting for your approval');
    const html = renderToStaticMarkup(<MemoryRouter><TaskContext task={waiting} stage="Stage 4 of 7 · Plan approval" obligation="The planner prepared a plan for your approval." next="Next: approve to start Build." primary={<button>Review plan</button>} /></MemoryRouter>);
    expect(html).toContain('Waiting for your approval');
    expect(html.match(/Stage 4 of 7/g)).toHaveLength(1);
    expect(html).toContain('Next: approve to start Build.');
    expect(html.indexOf('Review plan')).toBeGreaterThan(html.indexOf('</p></div>'));
  });
  const steps = Array.from({ length: 7 }, (_, index) => ({ step_id: String(index), label: `Stage label ${index}`, role: 'agent', agent_id: null, status: index < 3 ? 'completed' : index === 3 ? 'waiting_input' : 'pending', current: index === 3 }));
  it('folds only multiple completed stages before the current stage when space is short', () => {
    expect(foldCompleted(steps, 1000)).toEqual([]);
    expect(foldCompleted(steps, 700)).toEqual([0, 1, 2]);
    expect(foldCompleted(steps.map(step => ({ ...step, current: false })), 700)).toEqual([0, 1, 2]);
    expect(foldCompleted(steps.slice(2), 100)).toEqual([]);
  });
  it('exposes one current step, its true status and accessible stage positions without a heading', () => {
    const html = renderToStaticMarkup(<MemoryRouter><WorkflowProgress progress={{ steps, agent_ids: [], other_agent_ids: [], history: [] }} agents={[]} taskId="task" statusLabel="Waiting for your approval" onSelect={() => {}} /></MemoryRouter>);
    expect(html.match(/aria-current="step"/g)).toHaveLength(1);
    expect(html).toContain('Waiting for your approval');
    expect(html).toContain('Stage 4 of 7:');
    expect(html).not.toContain('workflow-progress-heading');
    expect(html).not.toContain('Working');
  });
  it.each([false, true])('renders the review reader with summary=%s and preserves technical content', summary => {
    const options = summary ? [{ type: 'plan_summary', node: 'plan', label: 'Planning', summary: '## What changes for you\nA simpler task page.\n### Details\nLess clutter.' }] : [];
    const html = renderToStaticMarkup(<PendingInput input={{ request_id: 'review', kind: 'review', prompt: '## Technical plan\nExact technical content', options }} headingId="task-input" approvalHint="Approving starts Build." />);
    expect(html).toContain('id="task-input"');
    expect(html).toContain('Review plan');
    expect(html).toContain('Full technical plan');
    expect(html).toContain('Exact technical content');
    expect(html).toContain('Approve plan');
    expect(html).toContain('Request changes');
    expect(html).not.toContain('pending-prompt');
    if (summary) {
      expect(html).toContain('A simpler task page.');
      const summarySection = html.match(/<section aria-label="Plain-language summary">([\s\S]*?)<\/section>/)?.[1];
      expect(summarySection).toBeDefined();
      expect(summarySection).toContain('<h3>Summary</h3>');
      expect(summarySection).toContain('<h4>What changes for you</h4>');
      expect(summarySection).toContain('<h5>Details</h5>');
      expect(summarySection).not.toMatch(/<h[12]\b/);
      expect(html).not.toContain('No plain-language summary');
      expect(html.indexOf('A simpler task page.')).toBeLessThan(html.indexOf('Full technical plan'));
    } else expect(html).toContain('No plain-language summary was recorded for this plan.');
  });
  it('ignores malformed summary options', () => {
    expect(planSummaries([null, {}, { type: 'plan_summary', summary: ' ' }, { type: 'plan_summary', node: 'p', label: 'Plan', summary: 'Readable' }]).map(item => item.summary)).toEqual(['Readable']);
  });
});
