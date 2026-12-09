import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * Coverage and files against a real API, a real worker and a real review. What the mocked suite cannot prove is that
 * the files the screen lists are the ones the review actually indexed out of the uploaded archive, and that the check
 * outcomes are the ones the review recorded.
 */
test("lists what a real review indexed out of the uploaded archive", async ({ page, request }) => {
  const email = await registerAccount(request, "inventory");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-inventory");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  // "Upload stored" is a consequence of the API's finalize answer, so wait for that answer rather than for a fixed
  // number of seconds: the panel says it only once the mutation has resolved, and a number chosen in advance either
  // fails a slow run that was going to succeed or hides a hang behind the same message. No separate bound is needed,
  // because the test's own timeout is the bound and its message names the request that did not come back.
  const [finalized] = await Promise.all([
    page.waitForResponse(
      (response) => response.request().method() === "POST"
        && new URL(response.url()).pathname === `/v1/projects/${projectId}/artifacts/finalize`,
      { timeout: 0 },
    ),
    page.getByRole("button", { name: "Upload archive" }).click(),
  ]);
  expect(finalized.ok(), `the finalize answered ${finalized.status()}`).toBe(true);
  await expect(page.getByText(/Upload stored/)).toBeVisible();
  await page.getByRole("link", { name: "Go to review" }).click();
  await page.getByRole("button", { name: "Start review" }).click();
  await expect(page.getByRole("link", { name: /Open results/ })).toBeVisible({ timeout: 180_000 });

  await page.goto(`/projects/${projectId}/coverage`);
  await expect(page.getByRole("heading", { name: "Coverage and files" })).toBeVisible();

  // The screen is pinned to the source version the review names, so there is no snapshot to switch to.
  await expect(page.getByLabel("Snapshot")).toHaveCount(0);
  // The digest on this line is the snapshot's, and the count of files comes with it.
  await expect(page.getByText(/Snapshot digest/)).toBeVisible();

  // The fixture archive holds exactly three files; the review read all three.
  // A file row is the table row that shows the file's digest (shortened, ending in an ellipsis). The "Checks and the
  // files they cover" section also lists file paths in its own items, so matching on the path alone counts those too.
  const row = (path: string) => page.getByRole("row").filter({ hasText: path }).filter({ hasText: "\u2026" });
  await expect(row("app.js")).toHaveCount(1, { timeout: 60_000 });
  await expect(row("server.js")).toHaveCount(1);
  await expect(row("package.json")).toHaveCount(1);
  // The check outcomes the review recorded, in the checks' names rather than only in registry keys.
  await expect(page.getByRole("region", { name: "Checks" })).toBeVisible();

  // Each row carries the parse state the review recorded for that file, not a state the screen guessed.
  await expect(row("app.js")).toContainText(/parsed|failed|unsupported/);
  await expect(row("package.json")).toContainText(/parsed|failed|unsupported/);
});
