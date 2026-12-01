import { defineConfig } from '@playwright/test'

// Runs against an already-running PayCare server (local or Azure):
//   BASE_URL=http://localhost:8000 npx playwright test
export default defineConfig({
  testDir: './e2e',
  timeout: 180_000,
  use: {
    baseURL: process.env.BASE_URL ?? 'http://localhost:8000',
    viewport: { width: 1440, height: 1000 },
    screenshot: 'only-on-failure',
    ...(process.env.CHROME_PATH ? { launchOptions: { executablePath: process.env.CHROME_PATH } } : {}),
  },
  reporter: [['list']],
})
