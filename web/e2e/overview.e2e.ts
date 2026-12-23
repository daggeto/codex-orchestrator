import { expect, expectNoSidewaysScroll, expectUsageAboveContent, fakeApi, test } from './orch';

test('overview groups tasks by what they need', async ({ page }) => {
  await fakeApi(page);
  await page.goto('/#/');
  const main = page.getByRole('main');
  await expect(main.getByRole('heading', { name: 'Your work' })).toBeVisible();
  await expect(main.getByText('1 task needs you. 1 running across 1 repository.')).toBeVisible();
  await expect(main.getByRole('link', { name: /Show lyrics next to the pitch lane/ }).first()).toBeVisible();
  await expect(main.getByText('1 worktree, 1 needs you')).toBeVisible();
  await expectNoSidewaysScroll(page);
  await expectUsageAboveContent(page);
  await expect(page).toHaveScreenshot('overview.png');
});

test('overview filters to failed tasks', async ({ page }) => {
  await fakeApi(page);
  await page.goto('/#/?view=failed');
  const rows = page.getByRole('main').locator('a.task-row');
  await expect(rows).toHaveCount(1);
  await expect(rows).toContainText('Show lyrics next to the pitch lane');
});
