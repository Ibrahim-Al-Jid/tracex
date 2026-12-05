import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const review = (scanId: string, state: string) => ({ scan_id: scanId, state, message: "The review finished.", ended_at: "2026-12-02T10:00:00Z" });

/** One project with two reviews, answered by route interception. */
async function projectWithReviews(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [review("s2", "completed"), review("s1", "failed")], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s1/findings**", (r) => r.fulfill(json(200, { items: [], next_cursor: null, scan_state: "failed" })));
}

test("moves between the project's sections and into a review from the reviews page", async ({ page }) => {
  await projectWithReviews(page);
  await page.goto("/projects/p1/overview");

  const sections = page.getByRole("navigation", { name: "Project sections" });
  await sections.getByRole("link", { name: "Reviews" }).click();

  await expect(page).toHaveURL(/\/projects\/p1\/reviews$/);
  await expect(page.getByRole("heading", { name: "Reviews" })).toBeVisible();
  await expect(page.getByText("2 reviews of this project")).toBeVisible();
  await expect(sections.getByRole("link", { name: "Reviews" })).toHaveAttribute("aria-current", "page");

  // The findings link carries the review that was picked here.
  await page.getByRole("link", { name: "Findings of review s1" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/findings\?review=s1$/);
  // Wait for the findings screen itself: the review links of the page just left also answer to the word "review".
  await expect(page.getByRole("heading", { name: "Findings" })).toBeVisible();
  await expect(page.getByLabel("Review", { exact: true })).toHaveValue("s1");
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
  await page.getByRole("navigation", { name: "Project sections" }).getByRole("link", { name: "Reviews" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/reviews$/);
  await expect(page.getByText("2 reviews of this project")).toBeVisible();

  // Escape closes the drawer without navigating, and the page behind it stays where it was.
  await open.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).toHaveURL(/\/projects\/p1\/reviews$/);
});
