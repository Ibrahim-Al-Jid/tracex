import { expect, test, type Page } from "@playwright/test";

/**
 * The profile page and the appearance choice behind it. The account id is the only thing the API knows about the
 * person, and the theme is per device, so both are checked here rather than in a unit test that never paints.
 */
const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

async function answered(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-7f3d91", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { enabled: false })));
}

test("shows the account id and switches the theme for this device only", async ({ page }) => {
  await answered(page);
  await page.goto("/profile");

  await expect(page.getByRole("heading", { name: "Profile", level: 1 })).toBeVisible();
  await expect(page.getByText("acc-7f3d91")).toBeVisible();

  await page.getByRole("button", { name: "Dark" }).click();
  await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("dark");
  const dark = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await page.getByRole("button", { name: "Light" }).click();
  await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("light");
  const light = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(light).not.toBe(dark);

  await page.reload();
  await expect.poll(() => page.evaluate(() => document.documentElement.getAttribute("data-theme"))).toBe("light");
  await expect(page.getByRole("button", { name: "Light" })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: "System" }).click();
  await expect.poll(() => page.evaluate(() => document.documentElement.hasAttribute("data-theme"))).toBe(false);
});
