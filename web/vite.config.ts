/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/setupTests.ts'],
    // Playwright owns `e2e/` (its own test runner, config and fixtures);
    // Vitest must never try to collect those specs.
    exclude: ['**/node_modules/**', '**/dist/**', 'e2e/**'],
  },
  // --- Phase D: labelling tool ---
  // `label.html` is its own page entry (web/src/labelling/), separate from
  // the dashboard's index.html, so defining rollupOptions.input here is only
  // adding a second entry point, not changing how index.html builds.
  build: {
    rollupOptions: {
      input: {
        main: 'index.html',
        label: 'label.html',
      },
    },
  },
  // --- end Phase D ---
})
