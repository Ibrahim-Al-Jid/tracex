import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { artifactsList, json } from "./support";

/**
 * Phase 1 frontend regression journeys, answered by route interception like journeys.spec.ts. They cover what the unit
 * suite cannot see in a browser: polling, downloads, focus, reflow at a phone width and reload parity on every
 * deep link. The real-backend twins are in e2e/real.
 */

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const stage = (id: string, label: string, state: string, reason: string | null = null) => ({
  stage: id, label, state, message: null, reason_code: reason, started_at: null, ended_at: null,
});
const status = (over: Record<string, unknown> = {}) => ({
  scan_id: "s1", state: "completed", message: "The review finished.", partial: false, started_at: "2026-12-03T10:00:00Z",
  ended_at: "2026-12-03T10:05:00Z", failure: null, report_available: true, agents: [],
  stages: [stage("ingest", "Prepare source", "completed"), stage("static_analysis", "Static analysis", "completed"), stage("report", "Publish report", "completed")],
  ...over,
});
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "partial", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: true, comparison: {}, code_index: {},
  findings: [{
    finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-001", validation_state: "needs_review",
    locator: { path: "src/a/very/long/path/that/keeps/going/and/going/to/test/reflow/session-handler.js", start_line: 42, end_line: 44 },
    evidence_digest: "b".repeat(64), merged_observations: 2, severity: "high", confidence: "medium", priority: "P1",
    occurrence_id: "o1", needs_review: true, lifecycle: "new", suggested_resolution: "Set secure: true on the session cookie.",
    evidence: [{ id: "e1", locator: { path: "src/session.js", start_line: 42 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
  }],
  coverage: {
    counts: { executed: 1, failed: 1, not_applicable: 1 },
    records: [
      { check_id: "CAP-WK-001-express-session", state: "executed", reason: null, eligible_count: 3, reviewed_count: 3 },
      { check_id: "agent:AGT-001", state: "failed", reason: "invalid_model_output", eligible_count: 3, reviewed_count: 0 },
      { check_id: "CAP-WK-019-npm-insecure-npmrc", state: "not_applicable", reason: "no .npmrc in the snapshot", eligible_count: 0, reviewed_count: 0 },
    ],
  },
  not_applicable: [{ check_id: "CAP-WK-019-npm-insecure-npmrc", reason: "no .npmrc in the snapshot" }],
  exclusions: [{ path: "vendor/bundle.zip", reason: "nested_archive_not_opened" }],
  model: { provider: "fake", models: ["fake-small"], calls: 8, charged_tokens: 20846, stopped: false },
  limitations: ["agent:AGT-001 did not finish (invalid_model_output); deterministic findings are unchanged"],
};
const connection = (id: string, provider: string, state: string) => ({ id, provider, status: state, created_at: "2026-12-01T09:00:00Z" });

// E1.4 copy, spelled out rather than imported so a reword in the source fails here. The first sentence is the server's,
// derived at read time for a body published before the sections existed; the other two are the producer's.
const PREDATES_SECTIONS_SENTENCE =
  "This report predates the declared and observed sections, so it lists no declared inputs.";
const DECLARED_STALE_NOTE =
  "A declaration below entered the system before the source version this review read, so what it describes may have changed since.";
const OBSERVED_NOTE =
  "Every finding in this report was observed in the reviewed tree; the entries are in `findings`.";

async function signedIn(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
}

test("follows a running scan until it finishes, then opens the report and exports it", async ({ page }) => {
  await signedIn(page);
  let polls = 0;
  await page.route("**/v1/projects/p1/scans/s1/status", (r) => {
    polls += 1;
    return r.fulfill(json(200, polls < 2
      ? status({ state: "running", message: "Static analysis is running.", report_available: false, ended_at: null, stages: [stage("ingest", "Prepare source", "completed"), stage("static_analysis", "Static analysis", "running"), stage("report", "Publish report", "queued")] })
      : status()));
  });
  let servedReport: Record<string, unknown> = report;
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, servedReport)));
  const exported = { format: "tracex-export-5", scan: { id: "s1", partial: true },
    summary: { total_findings: 1 }, findings: [{ id: "f1", location: report.findings[0]!.locator }], report };
  await page.route("**/v1/projects/p1/scans/s1/export", (r) => r.fulfill({
    status: 200, contentType: "application/json", body: JSON.stringify(exported, null, 2) + "\n",
  }));

  await page.goto("/projects/p1/scans/s1");
  await expect(page.getByRole("button", { name: "Cancel scan" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Open results/ })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("button", { name: "Cancel scan" })).toHaveCount(0);

  await page.getByRole("link", { name: /Open results/ }).click();
  // The old report address lands on the review workspace, for the run the link named.
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(page).toHaveURL(/\/projects\/p1\/reviews\/s1$/);
  await expect(page.getByText(/This run is partial/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Not applicable" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Exclusions" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Model use" })).toBeVisible();

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: /Export JSON/ }).click();
  const file = await (await download).path();
  const contents = readFileSync(file, "utf8");
  expect(contents).toContain('\n  "summary": {');
  expect(JSON.parse(contents)).toEqual(exported);

  // The same screen on the later body shapes. The two sections are independently optional in the contract, so the
  // assertions below are the ones a browser can make and the unit suite cannot: that the words the body supplies reach
  // the page on a report-4 body, and that the server's legacy sentence reaches it exactly once on a report-3 body.

  // A report-4 body carries both sections, and the screen shows what it was given.
  servedReport = {
    ...report,
    schema_version: "report-4",
    declared: {
      stale: true,
      stale_note: DECLARED_STALE_NOTE,
      items: [{
        kind: "openapi", label: "openapi.yaml", artifact_version_id: null, digest: null,
        source: null, captured_at: null, environment: null, stale: true, stale_note: DECLARED_STALE_NOTE,
      }],
    },
    observed: { scope_ids: ["sc-1"], finding_count: 1, note: OBSERVED_NOTE },
  };
  await page.goto("/projects/p1/reviews/s1");
  await expect(page.getByRole("heading", { name: "Declared" })).toBeVisible();
  await expect(page.getByText("openapi.yaml", { exact: true })).toBeVisible();
  await expect(page.getByRole("note")).toContainText(DECLARED_STALE_NOTE);
  await expect(page.getByRole("heading", { name: "Observed" })).toBeVisible();
  await expect(page.getByText(OBSERVED_NOTE, { exact: true })).toBeVisible();
  await expect(page.getByText("1 finding across 1 scope.", { exact: true })).toBeVisible();
  // A report-4 body is not a report that predates the sections, so that sentence is not on the page at all.
  await expect(page.getByText(PREDATES_SECTIONS_SENTENCE)).toHaveCount(0);

  // A report-3 body carries neither key, and the server appends the sentence about predating the sections to
  // `limitations`. It reaches the screen once: the summary renders the server's line, and the sections render nothing
  // rather than saying it a second time or composing copy of their own.
  servedReport = { ...report, schema_version: "report-3", limitations: [...report.limitations, PREDATES_SECTIONS_SENTENCE] };
  await page.goto("/projects/p1/reviews/s1");
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(page.getByText(PREDATES_SECTIONS_SENTENCE)).toHaveCount(1);
  await expect(page.getByRole("heading", { name: "Declared" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Observed" })).toHaveCount(0);
});

test("shows a failed scan with its reason and no report link", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/projects/p1/scans/s1/status", (r) =>
    r.fulfill(json(200, status({
      state: "failed", message: "The review stopped at static analysis.", report_available: false, partial: true,
      failure: { reason_code: "tool_timeout", message: "The analysis tool ran out of time." },
      stages: [stage("ingest", "Prepare source", "completed"), stage("static_analysis", "Static analysis", "failed", "tool_timeout"), stage("report", "Publish report", "skipped", "upstream_failed")],
    }))));
  await page.goto("/projects/p1/scans/s1");
  await expect(page.getByText("reason: tool_timeout").first()).toBeVisible();
  // This payload carries a reason code and no stage, so the sentence names no stage rather than inventing one; the run's
  // own message is shown, with the code kept as the reference beside it.
  await expect(page.getByText("The review failed: The analysis tool ran out of time.")).toBeVisible();
  await expect(page.getByText("tool_timeout", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: /Open results/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Cancel scan" })).toHaveCount(0);
});

test("reloads every deep link to the same screen", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/projects/p1/scans/s1/status", (r) => r.fulfill(json(200, status())));
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, report)));
  await page.route(artifactsList, (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter", "openai"] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: false })));
  await page.route("**/v1/github/installations", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/account", (r) => r.fulfill(json(200, { name: "Rana", username: "rana.dev" })));

  const screens: [string, string][] = [
    ["/home", "Welcome, rana.dev"],
    ["/projects/p1/overview", "Alpha"],
    ["/projects/p1/intake", "Input"],
    ["/projects/p1/scans/s1", "Review"],
    ["/projects/p1/reviews/s1", "Review results"],
    ["/settings/models", "Settings"],
  ];
  for (const [path, heading] of screens) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: heading, exact: true }).first()).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: heading, exact: true }).first()).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${path.replace(/\//g, "\\/")}$`));
  }
});

test("keeps the code-sharing choice the server answered and explains a refused change", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter", "openai"] })));
  let stored = false;
  let refuse = false;
  const bodies: unknown[] = [];
  await page.route("**/v1/account/code-sharing", (r) => {
    if (r.request().method() === "PUT") {
      if (refuse) return r.fulfill(json(500, { code: "internal", message: "Something failed.", request_id: "req-9" }));
      bodies.push(r.request().postDataJSON());
      stored = (r.request().postDataJSON() as { share_code_with_models: boolean }).share_code_with_models;
    }
    return r.fulfill(json(200, { share_code_with_models: stored }));
  });

  await page.goto("/settings/code-sharing");
  const toggle = page.getByLabel("Send source code to the model");
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(toggle).toBeChecked();
  await expect(page.getByRole("heading", { name: /Code sharing/ })).toContainText("on");
  expect(bodies).toEqual([{ share_code_with_models: true }]);

  refuse = true;
  await toggle.click();
  await expect(page.getByRole("alert")).toContainText("Something failed.");
  await expect(toggle).toBeChecked();
});

test("shows a revoked installation after GitHub withdraws access", async ({ page }) => {
  await signedIn(page);
  await page.route(artifactsList, (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  // The account list is read before the connection list, so a screen that cannot read it says so instead of this state.
  await page.route("**/v1/github/available-installations", (r) =>
    r.fulfill(json(200, {
      items: [{
        installation_id: "188919860", account_login: "acme", account_type: "Organization",
        permissions: { contents: "read", metadata: "read" }, suspended: false, registered: true, claimed: true, read_only: true,
      }],
    })));
  let revoked = false;
  await page.route("**/v1/github/installations", (r) =>
    r.fulfill(json(200, { items: [{ id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" }, state: revoked ? "revoked" : "active", created_at: "2026-12-01T09:00:00Z" }], next_cursor: null })));
  await page.route("**/v1/github/installations/g1/repositories", (r) => {
    revoked = true;
    return r.fulfill(json(409, { code: "github_access_revoked", message: "GitHub no longer gives TraceX access to this installation.", request_id: "req-5" }));
  });

  await page.goto("/projects/p1/intake");
  await expect(page.getByText("revoked", { exact: true })).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("no longer gives TraceX access");
  await expect(page.getByRole("button", { name: "Import repository" })).toBeDisabled();
});

test.describe("at a phone width", () => {
  test.use({ viewport: { width: 320, height: 640 } });

  test("opens the navigation drawer, traps focus, and gives it back on Escape", async ({ page }) => {
    await signedIn(page);
    await page.goto("/projects");
    const opener = page.getByRole("button", { name: "Open navigation" });
    await opener.click();
    const drawer = page.getByRole("dialog");
    await expect(drawer).toBeVisible();
    for (let i = 0; i < 12; i += 1) {
      await page.keyboard.press("Tab");
      // A native modal lets Tab leave through the browser's own UI, which shows as the body; it never reaches the page behind.
      expect(await drawer.evaluate((d) => d.contains(document.activeElement) || document.activeElement === document.body)).toBe(true);
    }
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await expect(opener).toBeFocused();
  });

  test("does not scroll sideways on any screen", async ({ page }) => {
    test.setTimeout(60_000);
    await signedIn(page);
    await page.route("**/v1/projects/p1/scans/s1/status", (r) => r.fulfill(json(200, status({
      agents: [{ agent_id: "AGT-001", name: "Source and configuration specialist", state: "completed", reason_code: null, message: null, started_at: null, ended_at: null, model_calls: 2, tokens: 1200 }],
    }))));
    await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, report)));
    await page.route(artifactsList, (r) => r.fulfill(json(200, { items: [{ artifact_id: "art1", artifact_version_id: "ver1", asset_id: "a1", kind: "source", digest: "0123456789abcdef0123456789abcdef", size_bytes: 2048, created_at: "2026-12-01T09:00:00Z" }], next_cursor: null })));
    await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [{ scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null }], next_cursor: null })));
    await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [connection("c-ready-0001", "openrouter", "ready"), connection("c-bad-00002", "openai", "invalid")] })));
    await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter", "openai"] })));
    await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: true })));
    await page.route("**/v1/github/installations", (r) => r.fulfill(json(200, { items: [{ id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" }, state: "active", created_at: "2026-12-01T09:00:00Z" }], next_cursor: null })));
    await page.route("**/v1/github/installations/g1/repositories", (r) => r.fulfill(json(200, { items: [{ repository_id: 7, full_name: "acme/a-repository-with-a-rather-long-name", private: true, default_branch: "main" }] })));
    await page.route("**/v1/projects/p1/scans/s1/findings**", (r) => r.fulfill(json(200, { items: [], next_cursor: null, scan_state: "completed" })));
    // The inventory carries the longest paths in the app, so the sideways-scroll walk visits it too.
    await page.route("**/v1/projects/p1/artifacts/ver1/inventory**", (r) => r.fulfill(json(200, {
      artifact_version_id: "ver1",
      snapshot: { id: "snap-1", normalized_digest: "f".repeat(64), created_at: "2026-12-02T10:00:00Z" },
      next_cursor: null,
      items: [{ path: "src/a/very/long/path/that/keeps/going/and/going/to/test/reflow/session-handler.js", digest: "d".repeat(64), language: "javascript", parse_state: "parsed" }],
    })));
    await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [{ id: "a1", identifier: "acme-api-with-a-rather-long-archive-name.zip", kind: "archive", exposure: "unknown", criticality: "unknown" }], next_cursor: null })));
    const row = { id: "e1", source_kind: "repository_file", locator: { path: "src/a/very/long/path/that/keeps/going/and/going/to/test/reflow/session-handler.js", start_line: 42, end_line: 44 }, content_digest: "c".repeat(64) };
    await page.route("**/v1/projects/p1/scans/s1/evidence**", (r) => {
      const one = new URL(r.request().url()).pathname.match(/\/evidence\/([^/]+)$/);
      return r.fulfill(json(200, one ? row : { items: [row], next_cursor: null }));
    });
    await page.route("**/v1/projects/p1/scans/s1/findings/f1", (r) => r.fulfill(json(200, {
      finding_id: "f1", occurrence_id: "o1", weakness_id: "WK-014", validation_state: "needs_review", observation_state: "observed",
      severity: "high", priority: "P1", confidence: "medium", score: 62.5, evidence: [row],
    })));

    for (const path of ["/", "/reset/confirm", "/projects", "/projects/p1/overview", "/projects/p1/reviews", "/projects/p1/inventory", "/projects/p1/findings", "/projects/p1/findings/f1?review=s1", "/projects/p1/evidence", "/projects/p1/intake", "/projects/p1/scans/s1", "/projects/p1/reviews/s1", "/settings"]) {
      await page.goto(path);
      await expect(page.getByRole("main")).toBeVisible();
      await page.waitForLoadState("networkidle");
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(0);
    }
  });
});
