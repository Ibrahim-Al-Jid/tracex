import { expect, test, type Page } from "@playwright/test";

/**
 * The workspace has two shapes and the width decides which: a 380px context rail beside the reading column from 1200px,
 * and a strip above the content below it. Measured from the boxes the two columns actually take.
 */
const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s2", state: "completed", message: "The review finished.", ended_at: "2026-12-02T09:00:00Z" };

async function answered(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: false })));
}

const boxes = async (page: Page) => {
  const main = await page.locator(".tx-workspace-main").boundingBox();
  const rail = await page.locator(".tx-context-rail").boundingBox();
  return { main, rail };
};

test("from 1200px the facts sit beside the page, 380px wide", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 900 });
  await answered(page);
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("complementary", { name: "Project context" })).toBeVisible();

  const { main, rail } = await boxes(page);
  expect(Math.round(rail?.width ?? 0)).toBe(380);
  // Beside, not below: the rail starts to the right of the main column and near its top.
  expect(rail?.x ?? 0).toBeGreaterThan((main?.x ?? 0) + (main?.width ?? 0) - 1);
  expect(Math.abs((rail?.y ?? 0) - (main?.y ?? 0))).toBeLessThan(40);
});

test("below 1200px the facts are a strip above the content", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 900 });
  await answered(page);
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("complementary", { name: "Project context" })).toBeVisible();

  const { main, rail } = await boxes(page);
  expect(rail?.y ?? 0).toBeLessThan(main?.y ?? 0);
  // The strip is as wide as the page: there is no second column to sit in.
  expect(Math.round(rail?.width ?? 0)).toBeGreaterThan(500);
});
