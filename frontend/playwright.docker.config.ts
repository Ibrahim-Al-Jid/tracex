import { defineConfig } from "@playwright/test";

/**
 * The one journey that needs the compose stack instead of a dev server, run by the `docker` CI job after that job has
 * already brought the stack up. `testDir` sits outside `e2e/` on purpose: `playwright.config.ts` and
 * `playwright.real.config.ts` are run by jobs with no docker daemon, so a spec under either testDir would be collected
 * by them and fail there for a reason that has nothing to do with the change.
 *
 * There is no `webServer` here. The subject is the compose stack, and a Vite dev server on another port would answer
 * the reload instead of the nginx container the test is about.
 *
 * There are no retries. A retry repeats the rebuild, and a rebuild that failed once is a result to read rather than to
 * run again.
 */
export default defineConfig({
  testDir: "./e2e-docker",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  reporter: process.env.CI ? "github" : "list",
  // Above the test's own 8-minute budget, and below the job's 20-minute cap. The order matters: the test's budget has
  // to fire first, because it throws inside the `finally` that puts the source file back, and Playwright's timer
  // cannot interrupt a blocking `execFileSync` anyway. This is the backstop, not the plan. A healthy run builds the
  // image and reloads in well under two minutes.
  timeout: 540_000,
  expect: { timeout: 30_000 },
  use: {
    // The address `compose.yaml` publishes the web service on (`ports: ["127.0.0.1:8080:80"]`), written as the
    // address rather than as `localhost`: `localhost` can resolve to ::1 first, and nothing listens there.
    baseURL: "http://127.0.0.1:8080",
    trace: "off",
  },
});
