import { expect, test, type Page } from "@playwright/test";

/**
 * The rail's width is the reader's: 64px of icons on a narrow screen, 240px when they say so, and the same width the
 * next time they come back. Measured from the box the rail actually takes, not from a class name.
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

const railWidth = async (page: Page) => {
  const box = await page.locator("aside.tx-rail").boundingBox();
  return Math.round(box?.width ?? 0);
};

test("a narrow screen starts with icons, and the reader's width is kept on the next visit", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  await answered(page);
  await page.goto("/projects/p1/overview");

  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
  expect(await railWidth(page)).toBe(64);
  // Collapsed is still navigable: the marks are there and each one still says what it is.
  await expect(page.locator("aside.tx-rail").getByRole("link", { name: "Projects" })).toBeVisible();

  await page.getByRole("button", { name: "Expand navigation" }).click();
  await expect.poll(() => railWidth(page)).toBe(240);

  await page.reload();
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
  await expect.poll(() => railWidth(page)).toBe(240);
});

test("a wide screen starts with the full rail", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await answered(page);
  await page.goto("/projects/p1/overview");

  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
  await expect.poll(() => railWidth(page)).toBe(240);

  await page.getByRole("button", { name: "Collapse navigation" }).click();
  await expect.poll(() => railWidth(page)).toBe(64);
});
