import { expect, test, type Page } from "@playwright/test";

/**
 * Route transitions, at the two ends that matter: a reader who asked for less motion gets none, and the app still
 * navigates for them. The animation itself is the stylesheet's, so this measures what the browser is actually running
 * rather than which class was applied.
 */
const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

async function answered(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
}

async function goToProjects(page: Page) {
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
  await page.locator("aside.tx-rail").getByRole("link", { name: "Projects" }).click();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
}

test("with reduced motion a route change runs no animation at all", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await answered(page);
  await goToProjects(page);

  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("with motion allowed the same route change is the one that moves", async ({ page }) => {
  await answered(page);
  await goToProjects(page);

  // The browser animates the change itself, so the two snapshots it made are what is running.
  await expect(page.locator(".tx-route")).toHaveCount(1);
  await expect.poll(() => page.evaluate(() => document.getAnimations().length)).toBeGreaterThan(0);
});
