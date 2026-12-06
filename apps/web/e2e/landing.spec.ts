import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

/** The public page and the sign-in it hands to, answered by route interception. */
async function publicPage(page: Page) {
  let signedIn = false;
  await page.route("**/v1/session", (r) =>
    r.fulfill(signedIn ? json(200, { account_id: "acc-1", csrf_token: "csrf" }) : json(401, { code: "unauthenticated", message: "Sign in required." })),
  );
  await page.route("**/auth/login", (r) => { signedIn = true; return r.fulfill(json(204, null)); });
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
}

test("reads what the product does and signs in from the page", async ({ page }) => {
  await publicPage(page);
  await page.goto("/");

  // The way in says what is reviewed, what it does not do and what happens to the code. The engine's stages are the
  // report's business, so the page does not walk a newcomer through them.
  for (const name of ["What you can review", "What it does not do", "Your code stays yours"]) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }

  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/#sign-in$/);
  await expect(page.getByLabel("Email")).toBeInViewport();

  await page.getByLabel("Email").fill("owner2@example.test");
  await page.getByLabel("Password").fill("a long enough password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole("main").getByRole("link", { name: "Alpha" })).toBeVisible();
});
