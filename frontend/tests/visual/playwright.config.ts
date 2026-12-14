import { defineConfig } from '@playwright/test'
import { resolve } from 'node:path'

export default defineConfig({
  forbidOnly: !!process.env.CI,
  outputDir: '../../test-results/visual',
  snapshotPathTemplate: '{testDir}/baselines/{projectName}/{arg}{ext}',
  updateSnapshots: 'none',
  projects: [
    { name: 'light', use: { colorScheme: 'light' } },
    { name: 'dark', use: { colorScheme: 'dark' } },
  ],
  use: {
    actionTimeout: 10_000,
    viewport: { width: 1440, height: 900 },
    locale: 'en-US',
    timezoneId: 'UTC',
  },
  expect: {
    timeout: 10_000,
    toHaveScreenshot: { animations: 'disabled', maxDiffPixels: 0, threshold: 0.01 },
  },
  webServer: [
    { dir: 'frontend', port: 4191 },
    { dir: 'lumlflow/frontend', port: 4192 },
    { dir: 'satellite/monitoring-ui', port: 4193 },
  ].map(({ dir, port }) => ({
    cwd: resolve(import.meta.dirname, '../../..', dir),
    command: `vite preview --outDir dist --host 127.0.0.1 --port ${port} --strictPort`,
    url: `http://127.0.0.1:${port}`,
  })),
})
