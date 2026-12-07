import { expect, test } from "@playwright/test";

/**
 * The reset link carries a single-use token, and this job has no delivery channel to read one from, so the success path
 * is covered by the mocked journey and the unit tests. What the real API adds here is the refusal: an unknown or used
 * token answers 400 `invalid_reset_token`, and a refused reset signs nobody in.
 */
test("refuses an unknown reset token and signs nobody in", async ({ page }) => {
  await page.goto("/reset/confirm?token=not-a-real-token");
  await page.getByLabel("New password").fill("a long enough password");
  await page.getByRole("button", { name: "Set new password" }).click();

  const alert = page.getByRole("alert");
  await expect(alert).toContainText("invalid or has expired");
  await expect(alert.getByRole("link", { name: "Request a new reset link" })).toBeVisible();

  await page.goto("/projects");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});
