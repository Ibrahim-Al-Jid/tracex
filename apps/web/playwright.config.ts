import { defineConfig } from "@playwright/test";

/**
 * Frontend journeys (B6). The API is answered by route interception, so the suite runs without the backend stack and
 * covers the browser behaviour unit tests cannot see: focus, navigation, reload parity and session expiry.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "on-first-retry",
    channel: process.env.CI ? undefined : "chrome",
  },
  webServer: {
    // Bind to 127.0.0.1 explicitly: on a clean runner `localhost` can resolve to ::1 first, and the readiness poll
    // on 127.0.0.1 would then never see the server.
    command: "npx vite --host 127.0.0.1 --port 4173 --strictPort",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
    stdout: "pipe",
    stderr: "pipe",
  },
});
