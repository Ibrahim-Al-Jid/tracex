import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

/**
 * A redeploy has to reach a browser that simply reloads. `frontend/nginx.conf` serves `/index.html` with
 * `Cache-Control: no-cache` and leaves the hashed assets on the default, so the shell is revalidated and the bundle
 * names it asks for are the ones the new image actually has.
 *
 * The sequence: load the page, add one marker statement to a source file, rebuild the web image, recreate only the
 * web service, then reload the page the browser already has. With that rule in place the reload must fetch a bundle
 * whose name it did not have, and that bundle must run.
 *
 * The stack under test is the `docker` CI job's own compose stack, already up. This file lives outside `e2e/` and
 * `e2e/real/` because both of those testDirs belong to jobs with no docker daemon.
 */
const REPO = fileURLToPath(new URL("../..", import.meta.url));
const ENTRY = fileURLToPath(new URL("../src/main.tsx", import.meta.url));

/**
 * One number for the whole test: build, restart, health wait and reload all draw from it. `execFileSync` blocks the
 * event loop, so Playwright's own timer cannot interrupt a compose call - a per-call ceiling would therefore multiply
 * rather than bound, and two calls at a large per-call value would outlast the job's budget without Playwright ever
 * being consulted. Every call gets what is left of this instead, and running out throws, so the `finally` below still
 * restores the source file.
 */
const BUDGET_MS = 480_000;

/** What is left of the budget, or a throw when there is nothing left. */
function remaining(deadline: number): number {
  const left = deadline - Date.now();
  if (left <= 0) throw new Error(`the test used its whole ${BUDGET_MS / 1_000}s budget before it finished`);
  return left;
}

/** The shell answers before the container is ready to serve it, so this waits for a 200 rather than for the port. */
async function waitForShell(baseURL: string, deadline: number): Promise<void> {
  for (;;) {
    try {
      // Each attempt is bounded by the budget as well as by its own five seconds: a request that hangs must not
      // outlast the number that governs the test, and a refused connection is not an error while time remains.
      const response = await fetch(baseURL, { signal: AbortSignal.timeout(Math.min(remaining(deadline), 5_000)) });
      if (response.ok) return;
    } catch {
      // Either the connection was refused or this attempt's own bound expired. The check below decides which matters.
    }
    if (remaining(deadline) <= 1_000) throw new Error(`the web container did not answer at ${baseURL} after the rebuild`);
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
}

test("a plain reload after a rebuilt bundle fetches the new asset", async ({ page, baseURL }) => {
  const deadline = Date.now() + BUDGET_MS;
  // Bounded by coreutils `timeout`, not by `execFileSync`'s own `timeout` option. That option sends SIGTERM and then
  // waits for the child: a child that ignores SIGTERM runs to completion regardless, which was measured here - a
  // `timeout: 2000` call returned after 20.0s. `timeout --kill-after` sends SIGTERM, waits the grace, then SIGKILLs,
  // and the same child was gone at 5.0s. The grace is the only part not covered by the budget, so the whole test is
  // bounded by BUDGET_MS plus one grace.
  const compose = (...args: string[]): void => {
    const seconds = String(Math.max(1, Math.ceil(remaining(deadline) / 1_000)));
    execFileSync("timeout", ["--signal=TERM", "--kill-after=15", seconds, "docker", "compose", ...args], {
      cwd: REPO,
      stdio: "inherit",
    });
  };
  const shell = baseURL ?? "http://127.0.0.1:8080";
  const original = readFileSync(ENTRY, "utf8");
  const marker = `docker-refresh-${Date.now()}`;

  const bundles = () =>
    page.evaluate(() =>
      Array.from(document.querySelectorAll("script[src]")).map((script) => (script as HTMLScriptElement).src),
    );

  await page.goto("/");
  const before = await bundles();
  // Nothing below is meaningful if the shell has no bundle to compare against.
  expect(before.length).toBeGreaterThan(0);

  try {
    // A statement rather than a comment: a minifier drops the comment and the bundle hash would not move. The file is
    // put back in `finally`, and the job's step after this one fails if anything under frontend/src is left changed.
    writeFileSync(
      ENTRY,
      `${original}\n// ${marker}\n(window as unknown as { __buildMarker?: string }).__buildMarker = ${JSON.stringify(marker)};\n`,
    );
    compose("build", "web");
    compose("up", "--detach", "--no-deps", "--force-recreate", "web");
    await waitForShell(shell, deadline);
  } finally {
    writeFileSync(ENTRY, original);
  }

  // Registered here and not earlier, so what is collected is what the reload fetched and nothing the rebuild or the
  // health wait did in the background.
  const requested: string[] = [];
  page.on("request", (request) => {
    if (request.resourceType() === "script") requested.push(request.url());
  });

  await page.reload();

  const after = await bundles();
  expect(after).not.toEqual(before);
  // The request is the assertion, not the markup: a shell that names the new bundle but is served from cache would
  // satisfy a markup comparison and still leave the browser on the old code.
  expect(requested).toEqual(expect.arrayContaining(after));
  expect(await page.evaluate(() => (window as unknown as { __buildMarker?: string }).__buildMarker)).toBe(marker);
});
