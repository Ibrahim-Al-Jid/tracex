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
  await page.getByRole("button", { name: "Start scan" }).click();
  await expect(page.getByRole("link", { name: /Open report/ })).toBeVisible({ timeout: 180_000 });

  await page.goto(`/projects/${projectId}/inventory`);
  await expect(page.getByRole("heading", { name: "Inventory" })).toBeVisible();

  // A review has run, so the newest snapshot is readable: the version picker is there and the "never read" line is not.
  await expect(page.getByLabel("Snapshot")).toBeVisible();
  await expect(page.getByText("No review has read this snapshot yet, so there is nothing indexed to show.")).toHaveCount(0);

  const files = page.getByRole("listitem").filter({ hasText: /\.(js|json|ts|md)$/ });
  const count = await files.count();
  expect(count, "the review indexed no file out of the fixture archive").toBeGreaterThan(0);
  // The row shows the path the review stored, and the parse state it recorded for it.
  await expect(files.first()).toBeVisible();
});
