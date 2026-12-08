import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * The explorer against a real API, a real worker and the evidence the pipeline actually stored. What the mock suite
 * cannot prove is that the rows the screen shows are the rows the review wrote, with the digest the review computed.
 */
test("reads the evidence a real review stored, and opens one row", async ({ page, request }) => {
  const email = await registerAccount(request, "evidence");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-evidence");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();
  await page.getByRole("button", { name: "Start review" }).click();

  // The worker runs the real pipeline; the results link is what proves the review finished.
  await expect(page.getByRole("link", { name: /Open results/ })).toBeVisible({ timeout: 180_000 });

  await page.goto(`/projects/${projectId}/evidence`);
  await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
  // The review is named by the selector beside this line, and the line uses the same words: the newest review is
  // "Latest review", never a second name for the review the selector is showing.
  await expect(page.getByText(/^Latest review · .* loaded$/)).toBeVisible();

  const openRow = page.getByRole("button", { name: /^Open evidence / });
  // This archive is the one the suite uses because it produces findings, so a finished review that stored no evidence
  // row is a fault in the pipeline, not a case to pass over: the empty screen has its own journey below.
  await expect(openRow.first()).toBeVisible({ timeout: 30_000 });

  await openRow.first().click();
  const panel = page.getByRole("region", { name: "Selected evidence" });
  await expect(panel).toBeVisible();
  // The digest is the review's own: 64 hex characters, shown in full when a row is opened.
  await expect(panel.getByText(/^[0-9a-f]{64}$/)).toBeVisible();
  await expect(panel).toContainText("Source");
  await expect(panel).toContainText("Locator");
});

test("says a project with no review has no evidence to explore", async ({ page, request }) => {
  const email = await registerAccount(request, "evidence-empty");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-evidence-empty");

  await page.goto(`/projects/${projectId}/evidence`);
  await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
  await expect(page.getByText("This project has no reviews yet")).toBeVisible();
  await expect(page.getByRole("link", { name: "Go to the project overview" })).toHaveAttribute(
    "href",
    `/projects/${projectId}/overview`,
  );
});
