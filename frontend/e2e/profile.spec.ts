import { expect, test, type Page } from "@playwright/test";

/**
 * The profile displays the active account. Appearance is a device preference on its settings screen.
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
  await page.route("**/v1/account", (r) => r.fulfill(json(200, {
    id: "acc-7f3d91", username: "sample.analyst", name: "Sample Analyst", email: "analyst@example.test",
    created_at: "2026-12-01T09:14:00Z", avatar_url: null, default_model: null,
    zip_max_compressed_bytes: 50 * 1024 * 1024,
  })));
}

test("shows the signed-in profile and keeps the theme on this device", async ({ page }) => {
  await answered(page);
  await page.goto("/profile");

  await expect(page.getByRole("heading", { name: "Profile", level: 1 })).toBeVisible();
  await expect(page.getByLabel("Username", { exact: true })).toHaveValue("sample.analyst");
  await expect(page.getByText("analyst@example.test")).toBeVisible();

  await page.goto("/settings/appearance");
  await expect(page.getByRole("heading", { name: "Appearance" })).toBeVisible();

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
