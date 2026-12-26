/**
 * The decision panel, with every API answer supplied by a route handler in this file.
 *
 * These are intercepted checks: they prove what the screen does with the answer it is given, and they cannot prove that
 * a decision is written. The write against a real server is `real/disposition.real.spec.ts`, which saves one decision
 * through this panel and then reads it back from the API.
 */
import { expect, test, type Page } from "@playwright/test";
import { json } from "./support";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null };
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

type Decision = { state: string; reason: string; expires_at: string | null; cause: string; at: string } | null;

/**
 * One finished review whose finding can be decided. The decision is kept in this closure and answered by the finding
 * route afterwards, which is what makes a reload mean something: the page has no state of its own to restore.
 */
async function review(page: Page, start: Decision) {
  let decision: Decision = start;
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, report)));
  await page.route("**/v1/projects/p1/scans/s1/findings**", (r) => {
    const url = new URL(r.request().url());
    if (url.pathname.endsWith("/findings/f1")) {
      return r.fulfill(json(200, {
        finding_id: "f1", occurrence_id: "o1", weakness_id: "WK-014", validation_state: "needs_review",
        observation_state: "observed", severity: "high", priority: "P1", confidence: "medium", score: 62.5,
        evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
        disposition: decision,
      }));
    }
    return r.fulfill(json(200, {
      items: [{
        finding_id: "f1", occurrence_id: "o1", weakness_id: "WK-014", validation_state: "needs_review",
        observation_state: "observed", severity: "high", priority: "P1", confidence: "medium", score: 62.5,
        evidence: [], disposition: decision,
      }],
      next_cursor: null, scan_state: "completed",
    }));
  });
  await page.route("**/v1/projects/p1/findings/f1/disposition", (r) => {
    const body = r.request().postDataJSON() as { state: string; reason: string; expires_at: string | null };
    decision = { state: body.state, reason: body.reason, expires_at: body.expires_at, cause: "owner", at: "2026-12-12T09:00:00Z" };
    return r.fulfill(json(200, decision));
  });
}

test("a false positive is recorded and is still there after a reload", async ({ page }) => {
  await review(page, null);
  await page.goto("/projects/p1/findings/f1?review=s1");

  const panel = page.getByRole("region", { name: "Decision" });
  await expect(panel.getByText("Nobody has decided about this finding yet, so it is open.")).toBeVisible();
  await panel.getByLabel("Set the decision to").selectOption("false_positive");
  await panel.getByLabel("Why this decision").fill("the framework sets this cookie, it is not our code");
  await panel.getByRole("button", { name: "Save decision" }).click();

  // The displayed state is a definition, not the option in the select that carries the same words.
  await expect(panel.getByTestId("decision-state")).toHaveText("False positive");
  await expect(panel.getByTestId("decision-cause")).toHaveText("Set by the owner of this project.");
  await expect(panel.getByText("the framework sets this cookie, it is not our code")).toBeVisible();

  // The page keeps nothing in memory: a reload reads the decision back from the API.
  await page.reload();
  const reloaded = page.getByRole("region", { name: "Decision" });
  await expect(reloaded.getByTestId("decision-state")).toHaveText("False positive");
  await expect(reloaded.getByText("the framework sets this cookie, it is not our code")).toBeVisible();
  await expect(reloaded.getByTestId("decision-cause")).toHaveText("Set by the owner of this project.");
});

test("an accepted risk past its date reads as open", async ({ page }) => {
  // The row the owner wrote, and the decision in force as the API answers it: an expired acceptance is open again.
  await review(page, { state: "open", reason: "accepted until the rewrite", expires_at: "2026-12-01T00:00:00Z", cause: "owner", at: "2026-11-01T09:00:00Z" });
  await page.goto("/projects/p1/findings/f1?review=s1");

  const panel = page.getByRole("region", { name: "Decision" });
  await expect(panel.getByTestId("decision-state")).toHaveText("Open");
  await expect(panel.getByText("accepted until the rewrite")).toBeVisible();
  // The expiry that passed is still shown, so a reader can see what was accepted and until when.
  await expect(panel.getByTestId("decision-expiry")).toContainText("2026-12-01");
  // Only the displayed state is asserted: the select carries "Accepted risk" as a choice either way.
  await expect(panel.getByTestId("decision-state")).not.toHaveText("Accepted risk");
});

test("the findings table says it is still checking a decision, not Open", async ({ page }) => {
  await review(page, null);
  // The decisions read is held open long enough for the column to be looked at before it answers. The answer covers the
  // finding and records no decision, which is what Open means.
  await page.route("**/v1/projects/p1/scans/s1/findings**", async (r) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await r.fulfill(json(200, {
      items: [{
        finding_id: "f1", occurrence_id: "o1", weakness_id: "WK-014", validation_state: "needs_review",
        observation_state: "observed", severity: "high", priority: "P1", confidence: "medium", score: 62.5,
        evidence: [], disposition: null,
      }],
      next_cursor: null, scan_state: "completed",
    }));
  });
  await page.goto("/projects/p1/reviews/s1");

  const cell = page.getByTestId("decision-f1");
  await expect(cell).toHaveText("Checking…");
  await expect(cell).not.toHaveText("Open");
  await expect(cell).toHaveText("Open", { timeout: 10_000 });
});

test("a row the answer did not cover is not called Open", async ({ page }) => {
  await review(page, null);
  // A successful answer that never mentions the finding says nothing about it: the cell must not fill that in.
  await page.route("**/v1/projects/p1/scans/s1/findings**", async (r) => {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    await r.fulfill(json(200, { items: [], next_cursor: null, scan_state: "completed" }));
  });
  await page.goto("/projects/p1/reviews/s1");

  const cell = page.getByTestId("decision-f1");
  await expect(cell).toHaveText("Not returned", { timeout: 10_000 });
  await expect(cell).not.toHaveText("Open");
});
