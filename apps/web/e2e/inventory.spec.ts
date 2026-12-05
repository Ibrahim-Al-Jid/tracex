import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const artifact = (version: string) => ({
  artifact_id: `art-${version}`, artifact_version_id: version, asset_id: "a1", kind: "archive",
  digest: `${version}000000000000000000000000000000000000000000000000000000000000000`.slice(0, 64),
  size_bytes: 2048, created_at: "2026-12-01T09:00:00Z",
});
const snapshot = { id: "snap-1", normalized_digest: "f".repeat(64), created_at: "2026-12-02T10:00:00Z" };

/** Two snapshots: the newest was read and indexed two files, the older was never read. */
async function twoSnapshots(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/artifacts", (r) =>
    // Oldest first, the way the API pages snapshots; the inventory opens the newest, which is listed last.
    r.fulfill(json(200, { items: [artifact("ver1"), artifact("ver2")], next_cursor: null })),
  );
  await page.route("**/v1/projects/p1/artifacts/ver2/inventory**", (r) =>
    r.fulfill(json(200, {
      artifact_version_id: "ver2", snapshot, next_cursor: null,
      items: [
        { path: "server/app.js", digest: "d".repeat(64), language: "javascript", parse_state: "parsed" },
        { path: "package.json", digest: "e".repeat(64), language: null, parse_state: "skipped" },
      ],
    })),
  );
  await page.route("**/v1/projects/p1/artifacts/ver1/inventory**", (r) =>
    r.fulfill(json(200, { artifact_version_id: "ver1", snapshot: null, next_cursor: null, items: [] })),
  );
}

test("reads what a review indexed, then a snapshot no review has read", async ({ page }) => {
  await twoSnapshots(page);
  await page.goto("/projects/p1/inventory");

  await expect(page.getByRole("heading", { name: "Inventory" })).toBeVisible();
  await expect(page.getByText("server/app.js")).toBeVisible();
  await expect(page.getByText("package.json")).toBeVisible();
  await expect(page.getByText(/2 files indexed/)).toBeVisible();

  // The older snapshot was never read, which is a different statement from a review that found nothing.
  await page.getByLabel("Snapshot").selectOption("ver1");
  await expect(page.getByText("No review has read this snapshot yet, so there is nothing indexed to show.")).toBeVisible();
  await expect(page).toHaveURL(/artifact=ver1$/);

  await page.reload();
  await expect(page.getByLabel("Snapshot")).toHaveValue("ver1");
  await expect(page.getByText("No review has read this snapshot yet, so there is nothing indexed to show.")).toBeVisible();
});
