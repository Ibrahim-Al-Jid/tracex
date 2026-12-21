import { expect, test, type Page } from "@playwright/test";
import { artifactsList, json } from "./support";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

/**
 * The account the screens read. The archive limit is on it because the intake screens state the limit the server
 * enforces rather than holding their own copy: without this the panel never learns a limit and its size check does not
 * run, which is exactly the state a signed-out browser would be in.
 */
const account = {
  id: "acc-1", name: "Test Analyst", username: "analyst", email: "analyst@example.test",
  created_at: project.created_at, avatar_url: null, default_model: null, zip_max_compressed_bytes: 50 * 1024 * 1024,
};

/** The signed-in shell with the API the journeys need. Each test starts from this state. */
async function signedIn(page: Page, overrides: { sessionStatus?: number } = {}) {
  await page.route("**/v1/session", (r) =>
    r.fulfill(json(overrides.sessionStatus ?? 200, { account_id: "acc-1", csrf_token: "csrf" })),
  );
  await page.route("**/v1/account", (r) => r.fulfill(json(200, account)));
  await page.route("**/v1/projects", (r) =>
    r.request().method() === "POST" ? r.fulfill(json(201, project)) : r.fulfill(json(200, { items: [project], next_cursor: null })),
  );
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route(artifactsList, (r) =>
    r.fulfill(json(200, {
      items: [{ artifact_id: "art1", artifact_version_id: "ver1", asset_id: "a1", kind: "source", digest: "0123456789abcdef0123456789abcdef", size_bytes: 2048, created_at: "2026-12-01T09:00:00Z" }],
      next_cursor: null,
    })),
  );
  await page.route("**/v1/model-connections", (r) =>
    r.fulfill(json(200, { items: [{ id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T09:00:00Z" }] })),
  );
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter", "openai"] })));
  await page.route("**/v1/projects/p1/scans", (r) =>
    r.request().method() === "POST"
      ? r.fulfill(json(202, { scan_id: "s1" }))
      : r.fulfill(json(200, { items: [], next_cursor: null })),
  );
}

test("signs in with a username and lands on Home", async ({ page }) => {
  let signedIn = false;
  await page.route("**/v1/session", (r) =>
    r.fulfill(signedIn ? json(200, { account_id: "acc-1", csrf_token: "csrf" }) : json(401, { code: "unauthenticated", message: "Sign in required." })),
  );
  await page.route("**/auth/login", (r) => {
    expect(r.request().postDataJSON().identifier).toBe("owner2");
    signedIn = true;
    return r.fulfill(json(204, null));
  });
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));

  await page.goto("/login");
  await page.getByLabel("Username or email").fill("owner2");
  await page.getByLabel("Password", { exact: true }).fill("a long enough password");
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/home$/);
  await expect(page.getByRole("main").getByRole("link", { name: "Alpha" })).toBeVisible();
});

test("creates a project and switches to it with the keyboard", async ({ page }) => {
  await signedIn(page);
  const beta = { ...project, id: "p2", name: "Beta" };
  let created = false;
  await page.route("**/v1/projects", async (route) => {
    if (route.request().method() === "POST") {
      expect(route.request().postDataJSON()).toEqual({ name: "Beta" });
      created = true;
      await route.fulfill(json(201, beta));
      return;
    }
    await route.fulfill(json(200, { items: created ? [project, beta] : [project], next_cursor: null }));
  });
  await page.route("**/v1/projects/p2", (route) => route.fulfill(json(200, beta)));
  await page.route("**/v1/projects/p2/assets", (route) => route.fulfill(json(200, { items: [], next_cursor: null })));
  await page.goto("/projects");
  await expect(page).toHaveURL(/\/home$/);
  await page.getByRole("button", { name: "Add project" }).click();
  await page.getByLabel("Project name").fill("Beta");
  await page.getByRole("button", { name: "Create project" }).click();
  await expect(page).toHaveURL(/\/projects\/p2\/intake\/source$/);
  await expect(page.getByRole("heading", { name: "Input" })).toBeVisible();

  await page.keyboard.press("ControlOrMeta+k");
  const search = page.getByLabel("Search TraceX");
  await expect(search).toBeFocused();
  await page.keyboard.type("alp");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/projects\/p1\/overview$/);
});

/**
 * IMP-48's other half, asserted where the query is the subject rather than incidental: the fixtures answer the artifact
 * list whatever query it carries, so this is the one place that pins what the client actually sends.
 */
test("asks the artifact list for the newest row, bounded, in one request", async ({ page }) => {
  await signedIn(page);
  const asked: string[] = [];
  // Registered after the helper, so Playwright answers with this one first.
  await page.route(artifactsList, async (r) => {
    asked.push(new URL(r.request().url()).search);
    await r.fulfill(json(200, { items: [], next_cursor: null }));
  });
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("heading", { level: 1, name: "Alpha" })).toBeVisible();

  await expect.poll(() => asked.length).toBe(1);
  const query = new URLSearchParams(asked[0]);
  expect(query.get("order"), "the route is asked for the other end").toBe("newest");
  expect(query.get("limit"), "one row, not a page").toBe("1");
});

test("keeps Home after a reload", async ({ page }) => {
  await signedIn(page);
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();
});

test("sends an expired session back to sign-in", async ({ page }) => {
  await signedIn(page, { sessionStatus: 401 });
  await page.goto("/projects");
  await expect(page.getByLabel("Username or email")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});

test("rejects a non-zip archive before uploading", async ({ page }) => {
  await signedIn(page);
  await page.goto("/projects/p1/intake/source");
  await page.locator("#archive").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("not a zip") });
  await expect(page.getByText(/Upload a .zip archive/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload archive" })).toBeDisabled();
});

test("states and enforces the archive limit the account serves", async ({ page }) => {
  await signedIn(page);
  // Registered after the helper, so Playwright answers with this one first: a limit that is not the deployed 50 MiB.
  await page.route("**/v1/account", (r) =>
    r.fulfill(json(200, { ...account, zip_max_compressed_bytes: 5 * 1024 * 1024 })),
  );
  await page.goto("/projects/p1/intake/source");
  await expect(page.getByText("One ZIP archive, up to 5 MiB.")).toBeVisible();
  await page.locator("#archive").setInputFiles({
    name: "big.zip", mimeType: "application/zip", buffer: Buffer.alloc(6 * 1024 * 1024),
  });
  await expect(page.getByText(/larger than 5 MiB/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload archive" })).toBeDisabled();
});

test("pins the connection and model picked for a scan", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/model-connections/conn-ready/models", (r) =>
    r.fulfill(json(200, { items: ["example/text:free"], free_items: ["example/text:free"] })),
  );
  let body: unknown = null;
  await page.route("**/v1/projects/p1/scans/s1/status", (r) =>
    r.fulfill(json(200, {
      scan_id: "s1", state: "queued", message: "The scan is queued.", partial: false, started_at: null, ended_at: null,
      failure: null, report_available: false, agents: [], stages: [],
    })),
  );
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/v1/projects/p1/scans")) body = r.postDataJSON();
  });

  await page.goto("/projects/p1/overview");
  await page.getByLabel("Model connection").selectOption("conn-ready");
  await page.getByLabel("Model", { exact: true }).selectOption("example/text:free");
  await page.getByRole("button", { name: "Start review" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/scans\/s1$/);
  expect(body).toEqual({ asset_id: "a1", model_connection_id: "conn-ready", model_id: "example/text:free" });
});

/**
 * The intake page answers to one address per input type, and the uploader's old address is a permanent move to its own.
 * This is the proof the item was waiting for: from an old uploader bookmark, the address it lands on, the query string
 * it kept, the controls it renders, and the screen it must not render - with the GitHub importer still its own screen.
 */
test("the old input address lands on the uploader, and the importer keeps its own", async ({ page }) => {
  await signedIn(page);
  // An old bookmark, with the query string the screen reads.
  await page.goto("/projects/p1/input?github_connection=1");

  // The address is the uploader's, exactly, and the query travelled with the redirect.
  await expect(page).toHaveURL(/\/projects\/p1\/intake\/source\?github_connection=1$/);
  // The uploader is rendered there: the dropzone's file input and the control it exists for.
  await expect(page.locator("#archive")).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload archive" })).toBeVisible();
  // And it is the uploader, not the importer: that region must not be on this screen at all.
  await expect(page.getByRole("heading", { name: "Import from GitHub" })).toHaveCount(0);

  // The importer's own address still renders the importer.
  await page.goto("/projects/p1/intake");
  await expect(page.getByRole("heading", { name: "Import from GitHub" })).toBeVisible();
  await expect(page.locator("#archive")).toHaveCount(0);
});

test("imports a repository through the intake screen", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/github/installations", (r) =>
    r.fulfill(json(200, {
      items: [{ id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" }, state: "active", created_at: "2026-12-01T09:00:00Z" }],
      next_cursor: null,
    })),
  );
  await page.route("**/v1/github/available-installations", (r) =>
    r.fulfill(json(200, {
      items: [{
        installation_id: "188919860", account_login: "acme", account_type: "Organization",
        permissions: { contents: "read", metadata: "read" }, suspended: false, registered: true, claimed: true, read_only: true,
      }],
    })),
  );
  await page.route("**/v1/github/installations/g1/repositories", (r) =>
    r.fulfill(json(200, { items: [{ repository_id: 7, full_name: "acme/api", private: true, default_branch: "main" }] })),
  );
  await page.route("**/v1/github/installations/g1/repositories/acme/api/refs", (r) =>
    r.fulfill(json(200, { repository: "acme/api", branches: ["main", "release"], tags: ["v1.0.0"] })),
  );
  await page.route("**/v1/github/installations/g1/repositories/acme/api/resolve**", (r) =>
    r.fulfill(json(200, {
      repository: "acme/api", ref: "main", commit: "9f1c2b7d4e5a6b8c0d1e2f3a4b5c6d7e8f901234",
      committed_at: "2026-12-01T10:00:00Z",
    })),
  );
  await page.route("**/v1/projects/p1/assets", (r) =>
    r.request().method() === "POST"
      ? r.fulfill(json(201, { id: "a9", identifier: "acme/api", kind: "source" }))
      : r.fulfill(json(200, { items: [], next_cursor: null })),
  );
  let body: unknown = null;
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/v1/projects/p1/github-intakes")) body = r.postDataJSON();
  });
  await page.route("**/v1/projects/p1/github-intakes", (r) =>
    r.fulfill(json(201, {
      artifact_id: "art1", artifact_version_id: "ver1", reused: false, repository: "acme/api",
      commit: "9f1c2b7d4e5a6b8c0d1e2f3a4b5c6d7e8f901234", ref: "main",
    })),
  );

  await page.goto("/projects/p1/overview");
  await page.getByRole("button", { name: "Actions for Alpha" }).click();
  await page.getByRole("link", { name: "Import from GitHub" }).click();
  await expect(page).toHaveURL(/\/projects\/p1\/intake$/);
  await page.getByLabel("Repository", { exact: true }).selectOption("acme/api");
  // The commit the branch names is shown before the import is offered, so the reader knows what will be read.
  await expect(page.getByText(/Will read commit/)).toContainText("committed 01 Dec 2026");
  await page.getByRole("button", { name: "Import repository" }).click();
  await expect(page.getByText(/Imported acme\/api at/)).toBeVisible();
  expect(body).toEqual({ asset_id: "a9", github_connection_id: "g1", repository: "acme/api", ref: null });
});
