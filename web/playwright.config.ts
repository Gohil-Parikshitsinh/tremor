import { defineConfig, devices } from '@playwright/test'

// Two independent e2e suites share this one config via Playwright's
// multi-project/multi-webServer support, so neither phase's suite needs its
// own config file:
//   - Phase C's dashboard suite (`e2e/*.spec.ts`): built app served via
//     `vite preview` on DASHBOARD_PORT.
//   - Phase D's labelling suite (`e2e/*.pw.ts`): dev server (HMR not needed,
//     but `vite` rather than `preview` keeps its server env vars simple) on
//     LABEL_PORT, serving web/label.html.
const DASHBOARD_PORT = Number(process.env.PW_WEB_PORT ?? 5173)
const LABEL_PORT = Number(process.env.PW_LABEL_PORT ?? 5174)
const dashboardURL = `http://localhost:${DASHBOARD_PORT}`
const labelURL = `http://localhost:${LABEL_PORT}`

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list']],
  timeout: 30_000,
  use: {
    trace: 'retain-on-failure',
    // This sandbox has no network access to download Playwright's own
    // browsers (see docs/DECISIONS.md P0-008's sibling note on egress
    // restrictions); the system's Chrome for Testing works identically for
    // this suite's purposes. A real CI runner can drop this override and use
    // Playwright's managed browser instead (`npx playwright install chromium`).
    launchOptions: {
      executablePath: process.env.PW_CHROME_PATH || '/usr/bin/google-chrome',
      args: ['--no-sandbox'],
    },
  },
  projects: [
    {
      name: 'dashboard',
      testMatch: '**/*.spec.ts',
      use: { ...devices['Desktop Chrome'], baseURL: dashboardURL },
    },
    {
      // Named `*.pw.ts` (not `*.spec.ts`) so vitest's own default test
      // discovery (configured in the shared web/vite.config.ts) never picks
      // this file up and tries to run it as a unit test.
      name: 'labelling',
      testMatch: '**/*.pw.ts',
      fullyParallel: false,
      use: { ...devices['Desktop Chrome'], baseURL: labelURL },
    },
  ],
  webServer: [
    {
      command: `pnpm exec vite preview --port ${DASHBOARD_PORT} --host 0.0.0.0`,
      url: dashboardURL,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
    },
    {
      command: `pnpm exec vite --port ${LABEL_PORT} --host 0.0.0.0 --strictPort`,
      url: labelURL,
      reuseExistingServer: !process.env.CI,
      timeout: 60_000,
      env: {
        VITE_API_BASE_URL: process.env.PW_API_BASE_URL ?? 'http://localhost:8000',
      },
    },
  ],
})
