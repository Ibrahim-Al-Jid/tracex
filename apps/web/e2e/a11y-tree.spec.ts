import { expect, test, type Page } from "@playwright/test";

/**
 * The nearest automated thing to a screen reader pass (B7): the accessibility tree the browser builds for the screens added after
 * B5, checked for the landmarks, headings, names and order a screen reader would announce. It is not speech: no NVDA, JAWS or
 * VoiceOver was run. It answers requests by interception, like the other journeys, and runs on every engine.
 */

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const stage = (id: string, label: string, state: string) => ({
  stage: id, label, state, message: null, reason_code: null, started_at: null, ended_at: null,
});
const scanStatus = {
  scan_id: "s1", state: "completed", message: "The review finished.", partial: false, started_at: "2026-12-03T10:00:00Z",
  ended_at: "2026-12-03T10:05:00Z", failure: null, report_available: true, agents: [],
  stages: [stage("ingest", "Prepare source", "completed"), stage("static_analysis", "Static analysis", "completed"), stage("report", "Publish report", "completed")],
};
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "partial", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: true, comparison: {}, code_index: {},
  findings: [{
    finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-001", validation_state: "needs_review",
    locator: { path: "src/session.js", start_line: 42, end_line: 44 }, evidence_digest: "b".repeat(64), merged_observations: 2,
    severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1", needs_review: true, lifecycle: "new",
    suggested_resolution: "Set secure: true on the session cookie.",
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
const installation = (state: string) => ({ id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" }, state, created_at: "2026-12-01T09:00:00Z" });

async function answerApi(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [{ scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null }], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s1/status", (r) => r.fulfill(json(200, scanStatus)));
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, report)));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [connection("c-ready-0001", "openrouter", "ready"), connection("c-bad-00002", "openai", "invalid")] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: true })));
  await page.route("**/v1/github/installations", (r) => r.fulfill(json(200, { items: [installation("active")], next_cursor: null })));
  await page.route("**/v1/github/installations/g1/repositories", (r) => r.fulfill(json(200, { items: [{ repository_id: 7, full_name: "acme/api", private: true, default_branch: "main" }] })));
}

test.describe("accessibility tree of the new screens", () => {
  test("GitHub intake: one landmark, headings in order, every control named", async ({ page }) => {
    await answerApi(page);
    await page.goto("/projects/p1/intake");
    await expect(page.getByRole("heading", { name: "Import from GitHub", level: 1 })).toBeVisible();
    await expect(page.getByRole("main")).toMatchAriaSnapshot(`
      - region "Import from GitHub":
        - navigation "Breadcrumb"
        - heading "Import from GitHub" [level=1]
        - region "Installations":
          - heading "Installations" [level=2]
          - textbox "Installation id"
          - button "Register installation"
        - region "Repository and commit":
          - heading "Repository and commit" [level=2]
          - combobox "Repository"
          - textbox "Ref"
          - button "Import repository"
    `);
    await expect(page.getByRole("main")).toHaveCount(1);
  });

  test("settings: the switch is a named checkbox with its state, the connection buttons say which connection", async ({ page }) => {
    await answerApi(page);
    await page.goto("/settings");
    const main = page.getByRole("main");
    await expect(main.getByRole("heading", { level: 1 })).toHaveText("Settings");
    const regions = await main.getByRole("region").evaluateAll((els) => els.map((e) => e.getAttribute("aria-labelledby") ? document.getElementById(e.getAttribute("aria-labelledby") ?? "")?.textContent?.trim() ?? "" : (e.getAttribute("aria-label") ?? "")));
    expect(regions.map((r) => (r.startsWith("Code sharing") ? "Code sharing" : r))).toEqual(["Settings", "Model connections", "Code sharing", "Add a connection"]);
    for (const name of ["Rotate key for openrouter", "Revoke openrouter connection", "Verify openai connection", "Rotate key for openai", "Revoke openai connection"]) {
      await expect(main.getByRole("button", { name, exact: true })).toBeVisible();
    }
    await expect(main.getByRole("checkbox", { name: "Send source code to the model" })).toBeChecked();
    await expect(main.getByRole("combobox", { name: "Provider" })).toBeVisible();
    await expect(main.getByRole("textbox", { name: "API key", exact: true })).toBeVisible();
  });

  test("workspace: the model picker is a named select that offers only ready connections", async ({ page }) => {
    await answerApi(page);
    await page.goto("/projects/p1/overview");
    const picker = page.getByRole("combobox", { name: "Model connection" });
    await expect(picker).toBeVisible();
    await expect(picker.getByRole("option").first()).toHaveText("No model: static analysis only");
    await expect(picker.getByRole("option")).toHaveCount(2);
  });

  test("report: coverage is a labelled table with headers, and the scroll region has a name", async ({ page }) => {
    await answerApi(page);
    await page.goto("/projects/p1/scans/s1/report");
    await expect(page.getByRole("heading", { name: "Report", level: 1 })).toBeVisible();
    await expect(page.getByRole("region", { name: "Coverage" })).toMatchAriaSnapshot(`
      - table "Every registered check and whether it ran":
        - rowgroup:
          - row "Check State Eligible Reviewed Reason":
            - columnheader "Check"
            - columnheader "State"
            - columnheader "Eligible"
            - columnheader "Reviewed"
            - columnheader "Reason"
    `);
    const headings = await page.getByRole("main").getByRole("heading").allTextContents();
    expect(headings.slice(0, 3)).toEqual(["Report", "Findings", "Coverage"]);
    expect(headings).toEqual(expect.arrayContaining(["Not applicable", "Model use", "Limitations"]));
  });
});
