import { expect, openProjectForm, registerAccount, signInAs, test } from "./support";

/**
 * Settings against the real API (B7): the code-sharing choice is stored by the server and survives a reload, and a
 * model connection goes from pending to ready through the real verification path without its key ever coming back.
 */
test.describe.configure({ mode: "serial" });

let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "settings");
});

test("keeps the code-sharing choice the server stored", async ({ page }) => {
  await signInAs(page, email);
  await page.getByRole("button", { name: "Account" }).click();
  await page.getByRole("menuitem", { name: "Settings" }).click();
  // Code sharing has its own address now; settings opens on the model connections.
  await page.getByRole("link", { name: "Code sharing" }).click();
  const toggle = page.getByLabel("Send source code to the model");
  await expect(toggle).not.toBeChecked();
  await expect(page.getByRole("heading", { name: /Code sharing/ })).toContainText("off");

  await toggle.click();
  await expect(page.getByRole("heading", { name: /Code sharing/ })).toContainText("on");
  await page.reload();
  await expect(page.getByLabel("Send source code to the model")).toBeChecked();

  await page.getByLabel("Send source code to the model").click();
  await expect(page.getByRole("heading", { name: /Code sharing/ })).toContainText("off");
  await page.reload();
  await expect(page.getByLabel("Send source code to the model")).not.toBeChecked();
});

test("adds a model connection, verifies it and never shows the key", async ({ page }) => {
  await signInAs(page, email);
  await page.goto("/settings");
  await expect(page.getByText("No model connections.")).toBeVisible();

  // The provider is a select that starts on nothing and is required, so it is chosen before the key.
  await page.getByLabel("Provider").selectOption("fake");
  await page.getByLabel("API key", { exact: true }).fill("sk-e2e-0123456789");
  await page.getByRole("button", { name: "Add connection" }).click();
  await expect(page.getByLabel("API key", { exact: true })).toHaveValue("");

  await expect(page.getByRole("listitem").filter({ hasText: "ready" })).toBeVisible();
  await expect(page.getByLabel("Model", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("listitem").filter({ hasText: "ready" })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("sk-e2e-0123456789");
});

test("offers only the ready connection and drops it once it is revoked", async ({ page }) => {
  await signInAs(page, email);
  await openProjectForm(page);
  await page.getByLabel("Project name").fill("e2e-picker");
  await page.getByRole("button", { name: "Create project" }).click();
  await page.getByRole("link", { name: "Overview" }).click();
  await expect(page.getByRole("heading", { name: "e2e-picker" })).toBeVisible();

  const picker = page.getByLabel("Model connection");
  await expect(picker.locator("option")).toHaveCount(2);
  await expect(picker.locator("option").nth(1)).toContainText("fake");

  await page.getByRole("button", { name: "Account" }).click();
  await page.getByRole("menuitem", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Revoke fake connection" }).click();
  // The API leaves a revoked connection out of the list, so Settings goes back to its empty state.
  await expect(page.getByText("No model connections.")).toBeVisible();

  await page.getByRole("link", { name: "Home" }).first().click();
  await page.getByRole("main").getByRole("link", { name: "e2e-picker" }).click();
  await expect(page.getByLabel("Model connection").locator("option")).toHaveCount(1);
  await expect(page.getByText("No ready connection.")).toBeVisible();
});
