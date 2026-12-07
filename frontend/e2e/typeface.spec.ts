import { expect, test } from "@playwright/test";

/**
 * The design names Inter, so the app has to carry it. Without the file every machine silently substitutes its own
 * sans-serif and the page still looks fine, which is exactly why this needs saying out loud in a test: the picture
 * would only differ from the next machine's picture, and nobody would know why.
 */
test("ships Inter and paints the body with it", async ({ page }) => {
  await page.goto("/login");
  // The page arrives as its own chunk, and the face is only fetched once there is text on screen to draw with it.
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();

  const family = await page.evaluate(() => getComputedStyle(document.body).fontFamily);
  expect(family.split(",")[0].trim().replace(/^["']|["']$/g, "")).toBe("Inter");

  // The face is really loaded, not merely named: a wrong url would leave the name in place and fall back.
  const loaded = await page.evaluate(async () => {
    await document.fonts.ready;
    return document.fonts.check("16px Inter");
  });
  expect(loaded).toBe(true);
});
