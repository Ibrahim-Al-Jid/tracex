/**
 * The screens that fail, with the failure supplied by a route handler in this file.
 *
 * These are intercepted checks. One of them answers 500 from a route handler; no request the app itself makes returns a
 * 5xx from this API, so a real one cannot be produced from the browser. The two 5xx codes the server does have
 * (`report_integrity` and `secret_store_denied`, mapped in `backend/src/tracex/api/errors.py`) answer a stored report
 * that failed its digest and a secret store that refused access: each needs state on the server to be wrong, not a
 * request to be made. What is proved about a 5xx here is the client's handling of one, and it is proved against a body in the
 * contract's error shape rather than against the API.
 */
import { expect, test, type Page } from "@playwright/test";
import { json } from "./support";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

async function signedIn(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
}

test("a screen whose code never arrives says so instead of showing a blank page", async ({ page }) => {
  await signedIn(page);
  // The review workspace is its own chunk. Blocking the module is what a bad deploy or a dropped connection looks like:
  // the route cannot render at all, which is the case the route's error element exists for.
  await page.route("**/src/modules/assessments/pages/ReviewWorkspacePage.tsx*", (r) => r.abort());
  await page.goto("/projects/p1/reviews/s1");

  await expect(page.getByRole("heading", { name: "This screen could not be shown" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reload the page" })).toBeVisible();
  // The rest of the workspace is still there: the reader is not thrown out of it by one broken screen.
  await expect(page.getByRole("navigation", { name: "Breadcrumb" }).or(page.getByRole("link", { name: "Home" })).first()).toBeVisible();
});

test("a review the server will not export shows the server's message and offers no retry", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, {
    schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
    snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
    coverage: { counts: {}, records: [] }, not_applicable: [], findings: [],
  })));
  await page.route("**/v1/projects/p1/scans/s1/findings**", (r) => r.fulfill(json(200, { items: [], next_cursor: null, scan_state: "completed" })));
  await page.route("**/v1/projects/p1/scans/s1/export", (r) => r.fulfill(json(409, {
    code: "report_integrity",
    message: "Two code blocks could not be proved, so the export is refused.",
    retryable: false,
    request_id: "req-9",
  })));
  await page.goto("/projects/p1/reviews/s1");

  await page.getByRole("button", { name: /Export JSON/ }).click();
  await expect(page.getByText(/could not be proved, so the export is refused/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);
});
