import { test as base, expect } from '@playwright/test';
import type { Page } from '@playwright/test';
import type { Navigation } from '../src/navigation';
import type { InstanceStatus, MergeEligibility, TaskRecord, TaskView, WorkflowProgress } from '../src/types';

/** The time every test runs at. Fixture times are relative to it. */
export const NOW = new Date('2026-03-10T10:00:00Z');
export const ago = (minutes: number) => new Date(NOW.getTime() - minutes * 60_000).toISOString();

const task = (id: string, title: string, patch: Partial<TaskRecord>): TaskRecord => ({
  task_id: id, workspace_id: 'worktree-1', title, prompt: `${title}.`, kind: 'workflow', archived_at: null, status: 'active',
  phase: 'Implement running', settings: {}, created_at: ago(180), updated_at: ago(5), completed_at: null, ...patch,
});
export const tasks = {
  waiting: task('task-waiting', 'Choose how exports are named', { status: 'waiting_input', phase: 'Plan approval needed', updated_at: ago(42) }),
  running: task('task-running', 'Add a search box to the song list', {}),
  failed: task('task-failed', 'Show lyrics next to the pitch lane', { status: 'failed', phase: 'Review failed', updated_at: ago(12), completed_at: ago(12) }),
  finished: task('task-finished', 'Rename the settings page', { status: 'completed', phase: 'Completed', updated_at: ago(60), completed_at: ago(60) }),
};
export const navigation: Navigation = {
  repositories: [{ repository_id: 'repo-1', name: 'sample-app', main_path: '/work/sample-app', available: true }],
  workspaces: [
    { workspace_id: 'main-1', repository_id: 'repo-1', kind: 'main', path: '/work/sample-app', branch: 'main', status: 'active', available: true },
    { workspace_id: 'worktree-1', repository_id: 'repo-1', kind: 'worktree', path: '/work/sample-app-lyrics', branch: 'orch/lyrics', status: 'active', available: true },
  ],
  tasks: Object.values(tasks),
};

export function progress(current: string, status: string): WorkflowProgress {
  const labels = { plan: 'Plan', implement: 'Implement', review: 'Review' };
  const ids = Object.keys(labels) as (keyof typeof labels)[];
  return {
    steps: ids.map((id, index) => ({ step_id: id, label: labels[id], role: id === 'implement' ? 'implementer' : 'reviewer', agent_id: null,
      status: id === current ? status : index < ids.indexOf(current as typeof id) ? 'completed' : 'pending', current: id === current })),
    agent_ids: [], other_agent_ids: [], history: [],
  };
}
export const taskView = (record: TaskRecord, patch: Partial<TaskView>): TaskView => ({
  task: record, agents: [], workflow: null, steps: [], pending_input: [], attachments: [], messages: [], ...patch,
});

/** Answers every request the app makes. Anything a test did not fake gets a 404, never a real backend. */
export async function fakeApi(page: Page, routes: Record<string, unknown> = {}) {
  const answers: Record<string, unknown> = {
    '/health': { status: 'ok' }, '/__backend': { state: 'running' }, '/api/navigation': navigation, '/api/missions': [],
    '/api/usage': { claude: { available: false, error: 'Not connected' }, codex: { available: false, error: 'Not connected' } },
    '/api/repositories/repo-1/pull-requests': { available: true, repository: 'sample-app', pull_requests: [] },
    '/api/workspaces/worktree-1/merge': {
      eligible: false, blockers: ['The task has not finished'], source_workspace_id: 'worktree-1', source_branch: 'orch/lyrics', source_sha: 'a1b2c3d',
      destination_workspace_id: 'main-1', destination_path: '/work/sample-app', destination_sha: 'e4f5a6b', latest_operation: null,
    } satisfies MergeEligibility,
    '/api/workspaces/worktree-1/instance': {
      runner: 'docker', state: 'stopped', setup: { state: 'ready', path: '.orch/dev/compose.yaml' }, docker: { state: 'available' },
    } satisfies InstanceStatus,
    ...routes,
  };
  await page.route(url => /^\/(api|health|__backend)(\/|$)/.test(url.pathname), route => {
    const { pathname } = new URL(route.request().url());
    if (route.request().method() === 'GET' && pathname in answers) return route.fulfill({ json: answers[pathname] });
    return route.fulfill({ status: 404, json: { error: 'Not faked in this test' } });
  });
}

/** Shows the app in the project's theme, at a fixed time, and fails a test when the page throws. */
export const test = base.extend<{ quiet: void }>({
  quiet: [async ({ page, colorScheme }, use) => {
    const errors: string[] = [];
    page.on('pageerror', error => errors.push(error.message));
    // The app follows its own saved theme, not the system's.
    await page.addInitScript(theme => localStorage.setItem('orchestrator.ui.theme.v1', theme), colorScheme === 'light' ? 'light' : 'dark');
    await page.clock.setFixedTime(NOW);
    await use();
    expect(errors).toEqual([]);
  }, { auto: true }],
});
export { expect };

/** The usage summary may float on wide screens, but on narrow ones it stays above the page content. */
export async function expectUsageAboveContent(page: Page) {
  if (page.viewportSize()!.width >= 1000) return;
  const usage = await page.getByRole('button', { name: /^Claude .*Codex/ }).boundingBox();
  const main = await page.getByRole('main').boundingBox();
  expect(usage!.y + usage!.height).toBeLessThanOrEqual(main!.y);
}

/** Nothing may stick out sideways. */
export async function expectNoSidewaysScroll(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
}
