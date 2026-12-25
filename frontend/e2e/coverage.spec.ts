import { expect, test, type Page } from "@playwright/test";
import type { components } from "../../src/generated/schema";
import { json } from "./support";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: "2026-12-02T10:00:00Z" };
const CAP = "CAP-WK-002-npm-lockfile";

/** One finished review that says which source version it read, and the files recorded against that version. */
async function oneReview(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s1/report", (r) =>
    // The contract's own report type, so this intercepted body cannot drift from what the API sends (1-F04).
    r.fulfill(json(200, <components["schemas"]["TracexReport"]>{
      schema_version: "1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-02T10:00:00Z",
      snapshot_digest: "a".repeat(64), artifact_version_id: "ver1", scopes: [], findings: [],
      coverage: {
        counts: { executed: 1, skipped: 1 },
        records: [
          { check_id: CAP, state: "executed", reason: null, eligible_count: 2, reviewed_count: 2 },
          { check_id: "CAP-WK-001-express-session", state: "skipped", reason: "no matching file", eligible_count: 0, reviewed_count: 0 },
        ],
      },
      not_applicable: [], exclusions: [],
      comparison: { new: 0, persisting: 0, reopened: 0, not_observed: [], not_comparable: [] }, limitations: ["No model was used."], partial: false, code_index: {},
    })),
  );
  // The version the report names. The snapshot list is not read at all, so this screen cannot offer another one.
  await page.route("**/v1/projects/p1/artifacts/ver1/inventory**", (r) =>
    r.fulfill(json(200, {
      artifact_version_id: "ver1",
      snapshot: { id: "snap-1", normalized_digest: "a".repeat(64), created_at: "2026-12-02T09:00:00Z" },
      next_cursor: null,
      // What the review left out rides on the inventory answer, which is where this screen reads it.
      exclusions: [{ path: "vendor/min.js", reason: "minified_bundle" }],
      items: [
        { path: "server/app.js", digest: "d".repeat(64), language: "javascript", parse_state: "parsed", eligible_capabilities: [CAP] },
        { path: "package.json", digest: "e".repeat(64), language: null, parse_state: "parsed", eligible_capabilities: [CAP] },
      ],
    })),
  );
}

test("reads what a review covered and the files it read, from its own source version", async ({ page }) => {
  await oneReview(page);
  await page.goto("/projects/p1/coverage");

  await expect(page.getByRole("heading", { name: "Coverage and files" })).toBeVisible();
  // What ran and what did not comes first, in the review's own words.
  await expect(page.getByText("1 check executed, 1 check skipped. Completion is not a coverage guarantee.")).toBeVisible();

  const checks = page.getByRole("region", { name: "Checks" });
  await expect(checks.getByText("skipped")).toBeVisible();
  await expect(checks.getByText("no matching file")).toBeVisible();

  // The files the review read, and what it left out.
  await expect(page.getByText("server/app.js", { exact: true })).toBeVisible();
  await expect(page.getByText("vendor/min.js")).toBeVisible();
  // Eligibility is a candidate list, and the page says so once rather than once per file.
  await expect(page.getByText(/Eligibility is not a result/)).toHaveCount(1);
  // One checks table and one files table: the derived check-to-file list is gone.
  await expect(page.getByRole("heading", { name: "Which files each check could read" })).toHaveCount(0);
  // There is no snapshot picker: the source is the review's, not the reader's to change.
  await expect(page.getByLabel("Snapshot")).toHaveCount(0);
});

test("lands the old Inventory address on the new screen", async ({ page }) => {
  await oneReview(page);
  await page.goto("/projects/p1/inventory");

  await expect(page).toHaveURL(/\/projects\/p1\/coverage$/);
  await expect(page.getByRole("heading", { name: "Coverage and files" })).toBeVisible();
});
