import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

/** Answers the confirm call so the screen's three outcomes can be driven without a backend. */
async function confirmAnswers(page: Page, status: number, body: unknown) {
  const seen: unknown[] = [];
  await page.route("**/auth/password-reset/confirm", async (r) => {
    seen.push(r.request().postDataJSON());
    await r.fulfill(json(status, body));
  });
  return seen;
}

test("sets a new password from a reset link and returns to sign-in", async ({ page }) => {
  const seen = await confirmAnswers(page, 204, null);
  await page.goto("/reset/confirm?token=tok-1");

  await page.getByLabel("New password").fill("a long enough password");
  await page.getByRole("button", { name: "Set new password" }).click();

  await expect(page.getByRole("heading", { name: "Password changed" })).toBeVisible();
  expect(seen).toEqual([{ token: "tok-1", new_password: "a long enough password" }]);

  await page.getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("says an expired link was refused and offers a new one", async ({ page }) => {
  await confirmAnswers(page, 400, { code: "invalid_reset_token", message: "Reset token is invalid or expired." });
  await page.goto("/reset/confirm?token=used");

  await page.getByLabel("New password").fill("a long enough password");
  await page.getByLabel("New password").press("Enter");

  const alert = page.getByRole("alert");
  await expect(alert).toContainText("invalid or has expired");
  await expect(alert.getByRole("link", { name: "Request a new reset link" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Password changed" })).toHaveCount(0);
});

test("refuses a short password before it reaches the API", async ({ page }) => {
  const seen = await confirmAnswers(page, 204, null);
  await page.goto("/reset/confirm?token=tok-1");

  await page.getByLabel("New password").fill("too short");
  await page.getByRole("button", { name: "Set new password" }).click();

  await expect(page.getByRole("alert")).toContainText("Use at least 12 characters.");
  expect(seen).toEqual([]);
});

test("says the link is incomplete when the address carries no token", async ({ page }) => {
  await page.goto("/reset/confirm");
  await expect(page.getByRole("heading", { name: "Reset link is incomplete" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Request a new reset link" })).toBeVisible();
  await expect(page.getByLabel("New password")).toHaveCount(0);
});
