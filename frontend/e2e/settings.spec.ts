import { expect, test } from "@playwright/test";

/** Settings is three sections, each at its own address, and the bare address lands on the first. */
const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });

test("settings sections each have their own address and the bare address lands on models", async ({ page }) => {
  await page.route("**/v1/**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter"] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: false })));

  await page.goto("/settings");
  await expect(page).toHaveURL(/\/settings\/models$/);
  const sections = page.getByRole("navigation", { name: "Settings sections" });
  await expect(sections.getByRole("link", { name: "Models" })).toHaveAttribute("aria-current", "page");

  await sections.getByRole("link", { name: "Code sharing" }).click();
  await expect(page).toHaveURL(/\/settings\/code-sharing$/);
  await expect(page.getByLabel("Send source code to the model")).toBeVisible();
  await expect(sections.getByRole("link", { name: "Code sharing" })).toHaveAttribute("aria-current", "page");

  await sections.getByRole("link", { name: "Appearance" }).click();
  await expect(page).toHaveURL(/\/settings\/appearance$/);
  await expect(page.getByRole("button", { name: "Dark" })).toBeVisible();

  // A reload keeps the section, which is what an address of its own is for.
  await page.reload();
  await expect(page).toHaveURL(/\/settings\/appearance$/);
  await expect(sections.getByRole("link", { name: "Appearance" })).toHaveAttribute("aria-current", "page");
});
