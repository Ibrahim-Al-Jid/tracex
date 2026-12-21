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
  // Two numbers bound two different things here, and they are not interchangeable.
  //
  // BUDGET_MS in the spec (480s) plus the 15-second kill grace bounds the compose build, the restart and the health
  // wait: the work that blocks, and that Playwright's timer cannot interrupt. This 540s bounds the test as Playwright
  // sees it - the reload and the assertions once the rebuild has returned. It sits above the budget on purpose, so the
  // budget fires first and the `finally` that restores the source file still runs.
  //
  // The measurement behind the grace bounds the command client under a synthetic child that ignores SIGTERM; it says
  // nothing about work the docker daemon does for itself. The duration of a real run on that runner is an estimate.
  timeout: 540_000,
  expect: { timeout: 30_000 },
  use: {
    // The address `compose.yaml` publishes the web service on (`ports: ["127.0.0.1:8080:80"]`), written as the
    // address rather than as `localhost`: `localhost` can resolve to ::1 first, and nothing listens there.
    baseURL: "http://127.0.0.1:8080",
    trace: "off",
  },
});
