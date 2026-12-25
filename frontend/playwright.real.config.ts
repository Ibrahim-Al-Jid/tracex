import { defineConfig } from "@playwright/test";

/**
 * The journeys that run against a real API instead of route interception (B6). They need the backend stack up:
 * PostgreSQL, the API on 127.0.0.1:8000 and a worker, which is what the `web-e2e-real` CI job starts. The Vite dev
 * server proxies /v1 and /auth to that API, so the browser talks to the same origin it would in production.
 */
export default defineConfig({
  testDir: "./e2e/real",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  // Both reporters in CI, not one instead of the other: the github one annotates a failure on the run and prints no
  // passing title, so a green run could not name the journeys it proved. A list reporter alongside it prints every
  // title with its outcome without replacing the annotations.
  reporter: process.env.CI ? [["github"], ["list"]] : "list",
  timeout: 240_000,
  expect: { timeout: 30_000 },
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "on-first-retry",
  },
  webServer: {
    command: "npm run dev -- --host 127.0.0.1 --port 4173 --strictPort",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
