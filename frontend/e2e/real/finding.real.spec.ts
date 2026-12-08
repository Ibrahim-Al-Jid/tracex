import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * The finding screen against a real API, a real worker and the review that produced the finding. The archive this
 * suite uses produces findings, so the row the results screen lists is the row this page opens: what the mock suite
 * cannot prove is that the finding's own address carries the review it belongs to and that the page behind it shows the
 * priority and the evidence the pipeline actually stored.
 */
test("opens a finding the real review produced, from the row that lists it", async ({ page, request }) => {
  const email = await registerAccount(request, "finding");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-finding");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();
  await page.getByRole("button", { name: "Start review" }).click();

  // The worker runs the real pipeline; the results link is what proves the review finished.
  const openResults = page.getByRole("link", { name: /Open results/ });
  await expect(openResults).toBeVisible({ timeout: 180_000 });
  await openResults.click();
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();

  // The findings table is the review's own list. A finished review with no finding is a fault in the fixture, not a
  // case to pass over: this archive is the one the suite keeps because it produces them.
  const table = page.getByRole("table", { name: "Findings" });
  const firstRow = table.locator("tbody tr").first();
  await expect(firstRow).toBeVisible({ timeout: 30_000 });
  await firstRow.click();

  // The pane beside the rows carries the way into the finding's own screen, on this review.
  const detail = page.getByRole("complementary", { name: "Finding detail" });
  const toFinding = detail.getByRole("link").first();
  const href = await toFinding.getAttribute("href");
  expect(href).toMatch(new RegExp(`^/projects/${projectId}/findings/[^/]+\\?review=`));

  await toFinding.click();
  await expect(page).toHaveURL(new RegExp(`/projects/${projectId}/findings/[^/?]+\\?review=`));

  // What the screen promises: the finding itself, the priority a person can set, the code the report carries and the
  // evidence rows the review stored.
  await expect(page.getByRole("heading", { name: "Priority" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
  await expect(page.getByText(/Where the check looked/)).toBeVisible();
});
