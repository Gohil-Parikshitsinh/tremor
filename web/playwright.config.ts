import { defineConfig, devices } from '@playwright/test'

// --- Phase D: labelling tool e2e ---
// Scoped to e2e/labelling.spec.ts, which drives web/label.html end to end
// against a real running API (`make up` + `make seed`, or the equivalent
// local `uvicorn`/`uv run` processes) — not a mock.
const PORT = Number(process.env.PW_WEB_PORT ?? 5174)
const baseURL = `http://localhost:${PORT}`

export default defineConfig({
  testDir: './e2e',
  // Named `*.pw.ts` (not `*.spec.ts`) so vitest's own default test discovery
  // (configured in the shared web/vite.config.ts) never picks this file up
  // and tries to run it as a unit test — no shared-config edit needed.
  testMatch: '**/*.pw.ts',
  fullyParallel: false,
  retries: 0,
  reporter: [['list']],
  timeout: 30_000,
  use: {
    baseURL,
    trace: 'retain-on-failure',
    // This sandbox has no network access to download Playwright's own
    // browsers (see docs/DECISIONS.md P0-008's sibling note on egress
    // restrictions), and its pre-cached Chromium build doesn't match this
    // `@playwright/test` version's expected revision. The system's Chrome
    // for Testing works identically for this suite's purposes. A real CI
    // runner can drop this override and use Playwright's managed browser
    // instead (`npx playwright install chromium`).
    launchOptions: {
      executablePath: process.env.PW_CHROME_PATH || '/usr/bin/google-chrome',
      args: ['--no-sandbox'],
    },
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: `pnpm exec vite --port ${PORT} --host 0.0.0.0 --strictPort`,
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
    env: {
      VITE_API_BASE_URL: process.env.PW_API_BASE_URL ?? 'http://localhost:8000',
    },
  },
})
// --- end Phase D ---
