import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s2", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 0, skipped: 0 }, records: [] }, not_applicable: [], findings: [],
};

const review = (scanId: string, state: string) => ({ scan_id: scanId, state, message: "The review finished.", ended_at: "2026-12-02T10:00:00Z" });

/** One project with two reviews, answered by route interception. */
async function projectWithReviews(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [review("s2", "completed"), review("s1", "failed")], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s2/report", (r) => r.fulfill(json(200, report)));
}

test("moves between the project's sections and into a review from the reviews page", async ({ page }) => {
  await projectWithReviews(page);
  await page.goto("/projects/p1/overview");

  const sections = page.getByRole("navigation", { name: "Project sections" });
  await sections.getByRole("link", { name: "Assessments" }).click();

  await expect(page).toHaveURL(/\/projects\/p1\/reviews$/);
  await expect(page.getByRole("heading", { name: "Reviews" })).toBeVisible();
  await expect(page.getByText("2 reviews of this project")).toBeVisible();
  await expect(sections.getByRole("link", { name: "Assessments" })).toHaveAttribute("aria-current", "page");

  // A finished review opens its results, which is the one place its report and its findings live.
  // A row of the table opens the review's results, not only the link at its end.
  await page.getByRole("row", { name: /completed/ }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/reviews\/s2$/);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Reviews" })).toBeVisible();
  await page.getByRole("link", { name: "Results of review s2" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/reviews\/s2$/);
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  // Results are their own section, and the nav says so on the screen that shows them.
  await expect(sections.getByRole("link", { name: "Findings" })).toHaveAttribute("aria-current", "page");
});

test("navigates on a phone through the drawer, by keyboard, and the drawer closes behind it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await projectWithReviews(page);
  await page.goto("/projects");

  const open = page.getByRole("button", { name: "Open navigation" });
  await expect(open).toBeVisible();
  await open.focus();
  await page.keyboard.press("Enter");

  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  await drawer.getByRole("link", { name: "Alpha" }).click();

  // Picking a project closes the drawer and opens its workspace, so the page behind is not left covered.
  await expect(page).toHaveURL(/\/projects\/p1\/overview$/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();

  // The sections are on the page itself at this width, not behind the drawer.
  await page.getByRole("navigation", { name: "Project sections" }).getByRole("link", { name: "Assessments" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/reviews$/);
  await expect(page.getByText("2 reviews of this project")).toBeVisible();

  // Escape closes the drawer without navigating, and the page behind it stays where it was.
  await open.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).toHaveURL(/\/projects\/p1\/reviews$/);
});

test("keeps the page header in place while a long page scrolls", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 640 });
  await projectWithReviews(page);
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, {
    items: Array.from({ length: 20 }, (_, index) => review(`s${index}`, "completed")), next_cursor: null,
  })));
  await page.goto("/projects/p1/reviews");
  await expect(page.getByRole("row", { name: /completed/ })).toHaveCount(20);

  const header = page.locator(".tx-page-header");
  const before = await header.boundingBox();
  expect(before).not.toBeNull();

  await page.evaluate(() => window.scrollTo(0, 600));
  // The page really moved, or the rest of this test proves nothing.
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);

  const after = await header.boundingBox();
  expect(after).not.toBeNull();
  expect(Math.abs(after!.y)).toBeLessThan(2);
  // The title and the page's own actions stay readable, not just the strip they sit on.
  await expect(page.getByRole("heading", { name: "Reviews", level: 1 })).toBeInViewport();
  await expect(page.getByRole("link", { name: "Start a review" })).toBeInViewport();
});
