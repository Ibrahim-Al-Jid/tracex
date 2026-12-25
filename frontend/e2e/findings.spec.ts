import { expect, test, type Page } from "@playwright/test";
import type { components } from "../../src/generated/schema";
import { json } from "./support";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
// Typed as the contract's own report, not as a shape typed here: this body is what the screen is shown instead of the
// server's answer, so a body the contract does not describe is a browser test proving the screen against a report the
// API cannot send. `npm run typecheck` holds it (1-F04). The comparison keys are the five the contract requires, with
// nothing compared: an empty object is a body the projection never produces.
const report: components["schemas"]["TracexReport"] = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: { new: 0, persisting: 0, reopened: 0, not_observed: [], not_comparable: [] }, code_index: {}, limitations: [],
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
  // The finding is a row now, and its title also stands in the pane beside it, so the row is what the reader lands on.
  await expect(page.getByRole("row", { name: /Session cookie without the HttpOnly attribute/ })).toBeVisible();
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

test("the findings are rows, and the picked row's detail sits beside them from 1200px", async ({ page }) => {
  await review(page);
  // A second finding, so a pick has somewhere to go.
  await page.route("**/v1/projects/p1/scans/s1/report", (r) =>
    r.fulfill(json(200, {
      ...report,
      findings: [
        report.findings[0],
        { ...report.findings[0], finding_id: "f2", weakness_id: "WK-002", locator: { path: "server.js", start_line: 9, end_line: 9 },
          suggested_resolution: "Set secure: true on the session cookie." },
      ],
    })),
  );

  // Below 1200px there is no room for a pane, so the rows are the page.
  await page.setViewportSize({ width: 1000, height: 900 });
  await page.goto("/projects/p1/reviews/s1");
  const pane = page.getByRole("complementary", { name: "Finding detail" });
  await expect(pane).toBeHidden();

  // From 1200px the picked row's detail sits beside the rows.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(pane).toBeVisible();
  await expect(pane).toContainText("Remove httpOnly: false.");

  await page.getByRole("row", { name: /line 9/ }).click();
  await expect(pane).toContainText("Set secure: true on the session cookie.");
  await expect(pane).not.toContainText("Remove httpOnly: false.");
});

test("a priority can be set with a reason, and the review keeps the one it recorded", async ({ page }) => {
  await review(page);
  const one = report.findings[0];
  await page.route("**/v1/projects/p1/scans/s1/findings/f1", (r) =>
    r.fulfill(json(200, {
      finding_id: one.finding_id, occurrence_id: one.occurrence_id, weakness_id: one.weakness_id,
      validation_state: one.validation_state, observation_state: "observed", severity: one.severity,
      priority: one.priority, confidence: one.confidence, score: 62.5, evidence: one.evidence,
    })),
  );
  const sent: { priority: string | null; reason: string; key: string }[] = [];
  await page.route("**/v1/projects/p1/findings/f1/override", (r) => {
    const body = JSON.parse(r.request().postData() ?? "{}") as { priority: string | null; reason: string };
    sent.push({ ...body, key: r.request().headers()["idempotency-key"] ?? "" });
    return r.fulfill(json(200, { applies_from: "next_scan", finding_id: "f1", priority: body.priority, reason: body.reason }));
  });

  await page.goto("/projects/p1/findings/f1?review=s1");
  const control = page.getByRole("region", { name: "Priority" });
  await expect(control).toContainText("This review recorded P1.");
  await page.getByLabel("Set the priority to").selectOption("P0");
  // The reason field is named for its control: the decision panel beside it has a reason of its own.
  await page.getByLabel("Why this priority").fill("It is reachable from the login route.");
  await page.getByRole("button", { name: "Save priority" }).click();

  // What the server answered is shown beside the review's own priority, and it says when it applies.
  await expect(page.getByTestId("your-priority")).toContainText("Your priority: P0, from the next review");
  // The review's priority is still the one the review recorded, and the header badge still says P1.
  await expect(control).toContainText("This review recorded P1.");
  await expect(page.getByText("P1", { exact: true }).first()).toBeVisible();
  expect(sent[0]?.priority).toBe("P0");
  expect(sent[0]?.key.length).toBeGreaterThanOrEqual(8);

  // There is no Undo: the previous override is not readable from here, so the only way back is another decision.
  await expect(page.getByRole("button", { name: "Undo" })).toHaveCount(0);
});

test("the finding shows the code block the review kept, and the report's own note when it kept none", async ({ page }) => {
  await review(page);
  const one = report.findings[0];
  await page.route("**/v1/projects/p1/scans/s1/report", (r) =>
    r.fulfill(json(200, {
      ...report,
      limitations: ["code blocks: 1 finding(s) show no block (size_cap)"],
      findings: [{
        ...one,
        snippet_status: "shown",
        snippet: {
          path: "server.js", start_line: 6, end_line: 6, digest: "c".repeat(64), masked_lines: 0,
          verification: "digest_verified",
          lines: [
            { number: 5, text: "app.use(session({", offending: false },
            { number: 6, text: "  cookie: { httpOnly: false },", offending: true },
          ],
        },
      }],
    })),
  );
  await page.route("**/v1/projects/p1/scans/s1/findings/f1", (r) =>
    r.fulfill(json(200, {
      finding_id: one.finding_id, occurrence_id: one.occurrence_id, weakness_id: one.weakness_id,
      validation_state: one.validation_state, observation_state: "observed", severity: one.severity,
      priority: one.priority, confidence: one.confidence, score: 62.5, evidence: one.evidence,
    })),
  );

  await page.goto("/projects/p1/findings/f1?review=s1");
  const code = page.getByRole("region", { name: "Code" });
  await expect(code.getByText("lines 6-6")).toBeVisible();
  await expect(code.getByText("digest-verified against the scan")).toBeVisible();
  // The finding's own line is marked, and the report's sentence about the block it dropped is repeated as written.
  await expect(code.locator('[data-offending="true"]')).toHaveCount(1);
  await expect(code.getByText("code blocks: 1 finding(s) show no block (size_cap)")).toBeVisible();
});
