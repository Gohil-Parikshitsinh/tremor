import { defineConfig, devices } from '@playwright/test'

const PORT = Number(process.env.PW_WEB_PORT ?? 5173)
const baseURL = `http://localhost:${PORT}`

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  retries: process.env.CI ? 1 : 0,
  reporter: [['list']],
  use: {
    baseURL,
    trace: 'retain-on-failure',
    // This sandbox has no network access to download Playwright's own
    // browsers (see docs/DECISIONS.md P0-008's sibling note on egress
    // restrictions); the system's Chrome for Testing works identically for
    // this suite's purposes. A real CI runner can drop this override and use
    // Playwright's managed browser instead.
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
    command: `pnpm exec vite preview --port ${PORT} --host 0.0.0.0`,
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
})
