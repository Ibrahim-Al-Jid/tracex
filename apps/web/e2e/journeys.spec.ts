import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

/** The signed-in shell with the API the journeys need. Each test starts from this state. */
async function signedIn(page: Page, overrides: { sessionStatus?: number } = {}) {
  await page.route("**/v1/session", (r) =>
    r.fulfill(json(overrides.sessionStatus ?? 200, { account_id: "acc-1", csrf_token: "csrf" })),
  );
  await page.route("**/v1/projects", (r) =>
    r.request().method() === "POST" ? r.fulfill(json(201, project)) : r.fulfill(json(200, { items: [project], next_cursor: null })),
  );
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans", (r) =>
    r.request().method() === "POST"
      ? r.fulfill(json(202, { scan_id: "s1" }))
      : r.fulfill(json(200, { items: [], next_cursor: null })),
  );
}

test("signs in and lands on the projects screen", async ({ page }) => {
  let signedIn = false;
  await page.route("**/v1/session", (r) =>
    r.fulfill(signedIn ? json(200, { account_id: "acc-1", csrf_token: "csrf" }) : json(401, { code: "unauthenticated", message: "Sign in required." })),
  );
  await page.route("**/auth/login", (r) => { signedIn = true; return r.fulfill(json(204, null)); });
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));

  await page.goto("/");
  await page.getByLabel("Email").fill("owner2@example.test");
  await page.getByLabel("Password").fill("a long enough password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/projects$/);
  await expect(page.getByRole("main").getByRole("link", { name: "Alpha" })).toBeVisible();
});

test("creates a project and switches to it with the keyboard", async ({ page }) => {
  await signedIn(page);
  await page.goto("/projects");
  await page.getByLabel("Project name").fill("Beta");
  await page.getByRole("button", { name: "New Project" }).click();
  await expect(page.getByRole("main").getByRole("link", { name: "Alpha" })).toBeVisible();

  await page.keyboard.press("ControlOrMeta+k");
  const search = page.getByLabel("Find a project");
  await expect(search).toBeFocused();
  await page.keyboard.type("alp");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/projects\/p1\/overview$/);
});

test("keeps the projects screen after a reload", async ({ page }) => {
  await signedIn(page);
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
});

test("sends an expired session back to sign-in", async ({ page }) => {
  await signedIn(page, { sessionStatus: 401 });
  await page.goto("/projects");
  await expect(page.getByLabel("Email")).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
});

test("rejects a non-zip archive before uploading", async ({ page }) => {
  await signedIn(page);
  await page.goto("/projects/p1/overview");
  await page.locator("#archive").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("not a zip") });
  await expect(page.getByText(/Upload a .zip archive/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload archive" })).toBeDisabled();
});
