import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: {
    counts: { executed: 1, skipped: 0 },
    records: [{ check_id: "CAP-WK-014-session-cookie-httponly", state: "executed", reason: null, eligible_count: 1, reviewed_count: 1 }],
  },
  not_applicable: [],
  findings: [
    {
      finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-014", validation_state: "needs_review",
      locator: { path: "server.js", start_line: 6, end_line: 6 }, evidence_digest: "c".repeat(64), merged_observations: 1,
      severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1", needs_review: true, lifecycle: "new",
      suggested_resolution: "Remove httpOnly: false.",
      evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
    },
  ],
};

/** One finished review, answered by route interception. */
async function review(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) =>
    r.fulfill(json(200, { items: [{ scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null }], next_cursor: null })),
  );
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, report)));
}

test("a saved findings link lands on that review's results, not on a second list", async ({ page }) => {
  await review(page);
  await page.goto("/projects/p1/findings?review=s1");

  // One destination: the review workspace, showing the same finding the old list would have.
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(page.getByText("Session cookie without the HttpOnly attribute")).toBeVisible();
  // The link's own query comes with it, by design, so a link that named a filter keeps naming it.
  await expect(page).toHaveURL(/\/projects\/p1\/reviews\/s1\?review=s1$/);
  // The old list screen is gone, so its heading cannot be what the reader lands on.
  await expect(page.getByRole("heading", { level: 1, name: "Findings" })).toHaveCount(0);
});

test("a findings link that names no review goes to the newest one", async ({ page }) => {
  await review(page);
  await page.goto("/projects/p1/findings");

  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(page).toHaveURL(/\/projects\/p1\/reviews\/s1$/);
});
