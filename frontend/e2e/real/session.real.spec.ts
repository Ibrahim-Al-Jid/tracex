import { expect, test } from "@playwright/test";
import { openProjectForm, registerAccount, signInAs } from "./support";

/** A session that ends while a screen is open, against the real API (B7). */
let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "session");
});

test("returns to sign-in when the session ends while a screen is open", async ({ page, context }) => {
  await signInAs(page, email);
  await expect(page.getByRole("heading", { name: /^Welcome/ })).toBeVisible();

  // The cookie goes away behind the open screen, as it does when the session is revoked or expires.
  await context.clearCookies();
  await openProjectForm(page);
  await page.getByLabel("Project name").fill("e2e-after-expiry");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});
