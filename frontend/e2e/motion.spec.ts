import { expect, test, type Page } from "@playwright/test";

/**
 * Motion, for the people who ask for less of it. The stylesheet turns animation and transition off under
 * prefers-reduced-motion; this suite proves it with the browser's own emulation, and proves the page still works
 * with the motion gone, because "no animation" and "no interaction" are easy to confuse. The control it reads is the
 * rename button, which lives on the project's own settings screen.
 */
const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s2", project_id: "p1", state: "completed", message: "The review finished.", created_at: "2026-12-02T09:00:00Z", stages: [], agents: [] };

async function answered(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s2/status", (r) => r.fulfill(json(200, scan)));
  await page.route("**/v1/projects/p1/scans/s2", (r) => r.fulfill(json(200, scan)));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { enabled: false })));
}

const motionOf = (page: Page, name: string) =>
  page.getByRole("button", { name }).evaluate((el) => {
    const s = getComputedStyle(el);
    return { animationName: s.animationName, animationDuration: s.animationDuration, transitionDuration: s.transitionDuration, transitionProperty: s.transitionProperty };
  });

test("with reduced motion, nothing animates and the page still works", async ({ page }) => {
  await answered(page);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/projects/p1/settings");

  const rename = await motionOf(page, "Rename");
  expect(rename.animationName, "no animation runs").toBe("none");
  expect(rename.transitionDuration, "no transition runs").toBe("0s");
  expect(rename.transitionProperty, "nothing is left to transition").toBe("none");

  // The motion is gone, the behaviour is not: the account menu opens, and a section link still lands.
  await page.getByRole("button", { name: "Account" }).click();
  await expect(page.getByRole("menu", { name: "Account" })).toBeVisible();
  await page.getByRole("menuitem", { name: "Settings" }).click();
  await expect(page).toHaveURL(/\/settings\/models$/);
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
});

test("with motion on, the same control carries its transition", async ({ page }) => {
  await answered(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/projects/p1/settings");

  const rename = await motionOf(page, "Rename");
  expect(rename.transitionProperty, "the button transitions its colours when motion is welcome").toContain("color");
  expect(rename.transitionDuration).not.toBe("0s");
});

test("a surface that opens something looks clickable, and a panel that does nothing does not", async ({ page }) => {
  await answered(page);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto("/projects/p1/overview");

  // The dropzone is a label around the file input, so the whole panel is the target.
  const dropzone = page.locator(".tx-dropzone").first();
  await expect(dropzone).toHaveCSS("cursor", "pointer");
  const durations = await dropzone.evaluate((el) => getComputedStyle(el).transitionDuration.split(", "));
  expect(durations.length).toBeGreaterThan(0);
  expect(durations.every((d) => d === "0.12s"), `the pointer answer uses the fast token, got ${durations.join(" ")}`).toBe(true);

  const idle = await dropzone.evaluate((el) => getComputedStyle(el).borderTopColor);
  await dropzone.hover();
  await expect.poll(() => dropzone.evaluate((el) => getComputedStyle(el).borderTopColor)).not.toBe(idle);

  // A panel that holds nothing to press keeps the ordinary pointer and does not lift.
  const panel = page.locator(".tx-panel").first();
  await expect(panel).toHaveCSS("cursor", "auto");
});
