import { ago, expect, expectNoSidewaysScroll, expectUsageAboveContent, fakeApi, progress, taskView, tasks, test } from './orch';

test('a stopped task says why and what to do next', async ({ page }) => {
  await fakeApi(page, {
    '/api/workflows/runs/run-1': {
      run: { run_id: 'run-1', workflow_name: 'feature', status: 'failed', updated_at: ago(12), state: {} },
      continuation: { available: true, reason: null, step: 'review', saved_step: 'review',
        steps: [{ step_id: 'plan', label: 'Plan' }, { step_id: 'implement', label: 'Implement' }, { step_id: 'review', label: 'Review' }] },
    },
    '/api/tasks/task-failed': taskView(tasks.failed, {
      workflow: { run_id: 'run-1', workflow_name: 'feature', status: 'failed', updated_at: ago(12), state: {} },
      workflow_progress: progress('review', 'failed'),
      failure_recovery: { run_id: 'run-1', category: 'step', problem: 'Review stopped.', next_step: 'Fix the overlap, then continue.',
        details: 'The lyrics cover the last pitch row.', progress: 'Plan and Implement are done.', reason: 'The lyrics cover the last pitch row.',
        reason_source: 'recorded', implemented: true },
    }),
  });
  await page.goto('/#/tasks/task-failed');
  const main = page.getByRole('main');
  await expect(main.getByRole('heading', { name: 'Show lyrics next to the pitch lane' })).toBeVisible();
  await expect(main.getByRole('heading', { name: 'Why it stopped' })).toBeVisible();
  await expect(main.getByText('The lyrics cover the last pitch row.').first()).toBeVisible();
  await expect(main.getByRole('heading', { name: 'Your next steps' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Continue from Review' })).toBeEnabled();
  await expectNoSidewaysScroll(page);
  await expectUsageAboveContent(page);
  await expect(page).toHaveScreenshot('task-stopped.png');
});

test('a running task shows its step and can be cancelled', async ({ page }) => {
  await fakeApi(page, {
    '/api/tasks/task-running': taskView(tasks.running, {
      workflow: { run_id: 'run-2', workflow_name: 'feature', status: 'running', updated_at: ago(5), state: {} },
      workflow_progress: progress('implement', 'active'),
    }),
  });
  const cancelled = page.waitForRequest(request => request.method() === 'POST' && request.url().endsWith('/api/tasks/task-running/cancel'));
  await page.goto('/#/tasks/task-running');
  const main = page.getByRole('main');
  await expect(main.getByRole('heading', { name: 'Implementer is working on this stage' })).toBeVisible();
  await expectNoSidewaysScroll(page);
  await expect(page).toHaveScreenshot('task-running.png');
  await main.getByRole('button', { name: 'Cancel execution' }).click();
  await cancelled;
});
