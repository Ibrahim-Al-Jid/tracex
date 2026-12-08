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

test("explores the public landing then signs in on its own route", async ({ page }) => {
  await publicPage(page);
  await page.goto("/");

  // The way in says what is reviewed, what it does not do and what happens to the code. The engine's stages are the
  // report's business, so the page does not walk a newcomer through them.
  for (const name of ["What you can review", "Review coverage", "Your code stays yours"]) {
    await expect(page.getByRole("heading", { name })).toBeVisible();
  }

  await expect(page.getByRole("form", { name: "Sign in" })).toHaveCount(0);
  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByLabel("Username or email")).toBeInViewport();

  await page.getByLabel("Username or email").fill("owner2@example.test");
  await page.getByLabel("Password", { exact: true }).fill("a long enough password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("main").getByRole("link", { name: "Alpha" })).toBeVisible();
});

for (const [width, height] of [[1280, 720], [1366, 768]]) {
  test(`shows the hero artwork and the three explainer blocks on a ${width}×${height} laptop`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toBeInViewport({ ratio: 1 });
    const art = page.locator(".landing-hero-art");
    await expect(art).toBeInViewport({ ratio: 0.5 });
    await expect(art).toHaveCSS("animation-name", "none");
    await expect(art).toHaveCSS("position", "absolute");
    const [headingBounds, artBounds] = await Promise.all([
      page.getByRole("heading", { level: 1 }).boundingBox(),
      art.boundingBox(),
    ]);
    expect(artBounds!.y).toBeLessThan(headingBounds!.y);
    expect(artBounds!.y + artBounds!.height).toBeGreaterThan(headingBounds!.y + headingBounds!.height);
    for (const name of ["What you can review", "Review coverage", "Your code stays yours"]) {
      await expect(page.getByRole("heading", { name })).toBeVisible();
      await expect(page.getByRole("heading", { name })).toHaveCSS("opacity", "1");
    }
    // Nothing about the block's visibility is tied to a scroll position: no scroll timeline, no entry animation.
    const details = page.locator(".landing-details");
    expect(await details.evaluate((el) => getComputedStyle(el).animationTimeline)).toBe("auto");
    expect(await details.evaluate((el) => getComputedStyle(el).animationName)).toBe("none");
    await expect(page.getByRole("region", { name: "Capabilities" })).toHaveCount(1);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: "Skip to content" })).toBeFocused();
    await page.getByRole("link", { name: "Start a review" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByLabel("Username or email")).toBeInViewport();
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeInViewport();
  });
}

test("opens account creation and password reset directly", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Get started" }).click();
  await expect(page).toHaveURL(/\/login\?mode=register$/);
  await expect(page.getByRole("heading", { level: 1, name: "Create account" })).toBeVisible();
  await page.getByRole("button", { name: "Back to sign in" }).click();
  await page.getByRole("button", { name: "Forgot password" }).click();
  await expect(page).toHaveURL(/\/login\?mode=reset$/);
  await expect(page.getByRole("heading", { level: 1, name: "Reset password" })).toBeVisible();
});

test("presents both auth forms on a phone without animated artwork", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/login");
  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
  await expect(main.getByRole("button", { name: "Sign in", exact: true })).toBeInViewport();
  await expect(main.locator("img, canvas")).toHaveCount(0);
  await page.getByRole("button", { name: "Create an account" }).click();
  await expect(main.getByRole("heading", { name: "Create account", exact: true })).toBeVisible();
  await expect(main.getByRole("button", { name: "Create account", exact: true })).toBeInViewport();
  await expect(main.locator("img, canvas")).toHaveCount(0);
  expect(await main.evaluate((element) => element.getAnimations({ subtree: true }).length)).toBe(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
