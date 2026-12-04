import { expect, test, type Page } from "@playwright/test";
import { createRequire } from "node:module";

/**
 * B7 accessibility re-audit of the screens added after the B5 pass: the GitHub intake, the model connection picker
 * on the workspace, the code-sharing switch in settings and the additions to the report. The unit suite runs axe in
 * jsdom, which cannot judge colour or target size. This runs axe in a real browser with both rules on, in both
 * colour schemes, at a desktop width and at 320px. It answers requests by interception, like the other journeys.
 */

// Chromium and WebKit only. Headless Firefox lost its content process ("Page crashed") on roughly half of the axe runs on the
// one-CPU, 2 GB machine this was tried on, with and without retries, so it gives no usable result and is not claimed.
test.skip(({ browserName }) => browserName === "firefox", "axe crashes headless Firefox on a small machine");

const axeSource = createRequire(import.meta.url).resolve("axe-core/axe.min.js");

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

const screens: [string, string, string][] = [
  ["GitHub intake", "/projects/p1/intake", "Import from GitHub"],
  ["Workspace with the model picker", "/projects/p1/overview", "Model connection"],
  ["Settings with code sharing", "/settings", "Send source code to the model"],
  ["Report with model use, exclusions and limitations", "/projects/p1/scans/s1/report", "Report"],
];

for (const scheme of ["light", "dark"] as const) {
  for (const [width, height] of [[1280, 900], [320, 640]]) {
    test.describe(`${scheme} scheme at ${width}px`, () => {
      test.use({ viewport: { width, height }, colorScheme: scheme });

      for (const [name, path, anchor] of screens) {
        test(`${name}: no axe violation, colour contrast and target size included`, async ({ page }) => {
          await answerApi(page);
          await page.goto(path);
          await expect(page.getByText(anchor, { exact: true }).first()).toBeVisible();
          await page.waitForLoadState("networkidle");
          await page.addScriptTag({ path: axeSource });
          const violations = await page.evaluate(async () => {
            const axe = (window as unknown as { axe: { run: (c: Document, o: object) => Promise<{ violations: { id: string; nodes: { target: string[] }[] }[] }> } }).axe;
            const result = await axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] } });
            return result.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
          });
          expect(violations).toEqual([]);
        });
      }
    });
  }
}

test.describe("keyboard on the new screens", () => {
  test.use({ viewport: { width: 1280, height: 900 } });

  test("the intake form is operable with the keyboard alone and every stop shows a focus outline", async ({ page }) => {
    await answerApi(page);
    await page.goto("/projects/p1/intake");
    await expect(page.getByRole("button", { name: "Import repository" })).toBeVisible();
    const stops: string[] = [];
    for (let i = 0; i < 24; i += 1) {
      await page.keyboard.press("Tab");
      const stop = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return null;
        const s = getComputedStyle(el);
        const name = el.getAttribute("aria-label") ?? el.textContent?.trim().slice(0, 40) ?? el.tagName;
        return { name: `${el.tagName.toLowerCase()} ${name}`, outline: parseFloat(s.outlineWidth) > 0 && s.outlineStyle !== "none" };
      });
      if (stop === null) continue;
      stops.push(stop.name);
      expect(stop.outline, `no focus outline on ${stop.name}`).toBe(true);
    }
    expect(stops.some((n) => n.startsWith("select") || n.startsWith("input"))).toBe(true);
  });

  test("the model picker and the code-sharing switch work with the keyboard", async ({ page }) => {
    await answerApi(page);
    await page.goto("/projects/p1/overview");
    const picker = page.getByLabel("Model connection");
    await picker.focus();
    await page.keyboard.press("ArrowDown");
    await expect(picker).toHaveValue("c-ready-0001");
    await page.goto("/settings");
    const toggle = page.getByLabel("Send source code to the model");
    // The control is rendered only once the stored value is known, so wait for it before moving focus.
    await expect(toggle).toBeChecked();
    await toggle.focus();
    await expect(toggle).toBeFocused();
    await expect(toggle).toHaveAttribute("aria-describedby", /.+/);
  });
});
