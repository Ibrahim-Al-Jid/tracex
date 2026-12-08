import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

/** A tiny in-memory project store, so the journey sees each call's effect on the next screen. */
type Stored = { id: string; name: string; state: string; created_at: string };

async function store(page: Page) {
  const projects: Stored[] = [];
  let next = 1;

  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", async (r) => {
    if (r.request().method() === "POST") {
      const body = r.request().postDataJSON() as { name: string };
      const created = { id: `p${next++}`, name: body.name, state: "active", created_at: "2026-12-01T09:14:00Z" };
      projects.push(created);
      return r.fulfill(json(201, created));
    }
    return r.fulfill(json(200, { items: projects.filter((p) => p.state !== "deleting"), next_cursor: null }));
  });
  await page.route(/\/v1\/projects\/p\d+(\/.*)?$/, async (r) => {
    const url = new URL(r.request().url());
    const id = url.pathname.split("/")[3] ?? "";
    const found = projects.find((p) => p.id === id);
    const restoring = r.request().method() === "POST" && url.pathname.endsWith("/restore");
    if (found === undefined || (found.state === "deleting" && !restoring)) {
      return r.fulfill(json(404, { code: "not_found", message: "No such project." }));
    }
    const method = r.request().method();
    if (method === "PATCH") {
      found.name = (r.request().postDataJSON() as { name: string }).name;
      return r.fulfill(json(200, found));
    }
    if (method === "DELETE") {
      found.state = "deleting";
      // The API answers the delete with the state alone, and a deleted project is no longer readable.
      return r.fulfill(json(202, { state: "deleting" }));
    }
    if (method === "POST" && url.pathname.endsWith("/restore")) {
      found.state = "active";
      return r.fulfill(json(200, found));
    }
    if (url.pathname.endsWith("/assets")) return r.fulfill(json(200, { items: [], next_cursor: null }));
    if (url.pathname.endsWith("/artifacts")) return r.fulfill(json(200, { items: [], next_cursor: null }));
    if (url.pathname.endsWith("/scans")) return r.fulfill(json(200, { items: [], next_cursor: null }));
    return r.fulfill(json(200, found));
  });
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter", "openai"] })));
}

test("creates a project, renames it, deletes it and brings it back", async ({ page }) => {
  await store(page);
  await page.goto("/projects");

  await page.getByRole("button", { name: "Add project" }).click();
  await page.getByLabel("Project name").fill("acme-api");
  await page.getByRole("button", { name: "Create project" }).click();

  await expect(page).toHaveURL(/\/projects\/p1\/input$/);
  await expect(page.getByRole("heading", { level: 1, name: "Input" })).toBeVisible();

  // Renaming and deleting are the project's own settings, not the workspace's, so the journey goes where they live.
  await page.getByRole("button", { name: "Actions for acme-api" }).click();
  await page.getByRole("region", { name: "Projects" }).getByRole("link", { name: "Project settings" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/settings$/);
  await page.getByRole("button", { name: "Rename" }).click();
  await page.getByLabel("Project name").fill("acme-api-v2");
  await page.getByRole("button", { name: "Save name" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "acme-api-v2" })).toBeVisible();

  await page.getByRole("button", { name: "Actions for acme-api-v2" }).click();
  await page.getByRole("button", { name: "Delete project" }).click();
  await expect(page.getByText("Delete acme-api-v2?")).toBeVisible();
  await page.getByRole("button", { name: "Yes, delete" }).click();
  await expect(page.getByRole("heading", { name: "This project is being deleted" })).toBeVisible();

  await page.getByRole("button", { name: "Restore project" }).click();
  await expect(page.getByRole("heading", { name: "This project is being deleted" })).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 1, name: "acme-api-v2" })).toBeVisible();

  // The renamed project is what the list shows, so the two screens never disagree.
  await page.goto("/projects");
  const list = page.locator("aside.tx-rail");
  await expect(list.getByRole("link", { name: "acme-api-v2" })).toBeVisible();
  await expect(list.getByRole("link", { name: "acme-api", exact: true })).toHaveCount(0);
});
