import { defineConfig } from '@playwright/test';

// Orch sets ORCH_UI_PORT when it runs these tests, so runs never share a dev server.
const port = Number(process.env.ORCH_UI_PORT ?? 4319);
const sizes = { phone: { width: 400, height: 900 }, desktop: { width: 1280, height: 900 } };

export default defineConfig({
  testDir: './e2e',
  // Not *.spec.ts or *.test.ts, so vitest leaves these files alone.
  testMatch: '*.e2e.ts',
  forbidOnly: true,
  reporter: 'list',
  // Text renders a little differently between macOS versions, but not across this much of a page.
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.005 } },
  use: { baseURL: `http://127.0.0.1:${port}`, locale: 'en-GB', timezoneId: 'Europe/Vilnius', trace: 'off' },
  projects: Object.entries(sizes).flatMap(([size, viewport]) => (['light', 'dark'] as const).map(colorScheme => ({
    name: `${size}-${colorScheme}`, use: { browserName: 'chromium' as const, viewport, colorScheme },
  }))),
  webServer: {
    // What `npm run dev` runs, but always on this Node: npm can pick up an older one from a parent folder.
    command: `"${process.execPath}" node_modules/vite/bin/vite.js --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: false,
  },
});
