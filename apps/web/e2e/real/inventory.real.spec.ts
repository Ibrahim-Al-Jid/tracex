import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, registerAccount, signInAs } from "./support";

/**
 * The inventory against a real API, a real worker and a real review. What the mocked suite cannot prove is that the
 * files the screen lists are the ones the review actually indexed out of the uploaded archive.
 */
test("lists what a real review indexed out of the uploaded archive", async ({ page, request }) => {
  const email = await registerAccount(request, "inventory");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-inventory");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: "Start review" }).click();
  await expect(page.getByRole("link", { name: /Open results/ })).toBeVisible({ timeout: 180_000 });

  await page.goto(`/projects/${projectId}/inventory`);
  await expect(page.getByRole("heading", { name: "Inventory" })).toBeVisible();

  // A review has run, so the newest snapshot is readable: the version picker is there and the "never read" line is not.
  await expect(page.getByLabel("Snapshot")).toBeVisible();
  await expect(page.getByText("No review has read this snapshot yet, so there is nothing indexed to show.")).toHaveCount(0);

  // The picker comes from the snapshot list, which is a separate request from the file list, so it says nothing about
  // whether the rows have arrived. The fixture archive holds exactly three files; the review read all three.
  // A file row is the list item that shows the file's digest (shortened, ending in an ellipsis). The "Checks and the
  // files they cover" section also lists file paths in its own items, so matching on the path alone counts those too.
  const row = (path: string) => page.getByRole("listitem").filter({ hasText: path }).filter({ hasText: "\u2026" });
  await expect(row("app.js")).toHaveCount(1, { timeout: 60_000 });
  await expect(row("server.js")).toHaveCount(1);
  await expect(row("package.json")).toHaveCount(1);
  await expect(page.getByText(/3 files indexed/)).toBeVisible();

  // Each row carries the parse state the review recorded for that file, not a state the screen guessed.
  await expect(row("app.js")).toContainText(/parsed|failed|unsupported/);
  await expect(row("package.json")).toContainText(/parsed|failed|unsupported/);
});
