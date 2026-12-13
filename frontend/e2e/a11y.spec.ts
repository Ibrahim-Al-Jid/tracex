import { expect, test, type Page } from "@playwright/test";
import { createRequire } from "node:module";

/**
 * axe-core over the screens a reader actually lands on. It runs against the built app with the API mocked, so what it
 * sees is the markup the browser gets. Serious and critical violations fail; minor ones are printed and counted.
 */
const axePath = createRequire(import.meta.url).resolve("axe-core/axe.min.js");

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = {
  scan_id: "s1",
  project_id: "p1",
  state: "completed",
  message: "",
  created_at: "2026-12-02T09:14:00Z",
  ended_at: "2026-12-02T09:20:00Z",
};

async function answered(page: Page) {
  // Playwright invokes the most recently registered match first, so register the fallback first.
  await page.route("**/v1/**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/account", (r) => r.fulfill(json(200, {
    id: "acc-1", name: "Test Analyst", username: "analyst", email: "analyst@example.test", created_at: project.created_at,
    default_model: null, avatar_url: null, zip_max_compressed_bytes: 50 * 1024 * 1024,
  })));
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, {
    scan_id: "s1", run_id: "r1", status: "completed", generated_at: scan.ended_at, snapshot_digest: "a".repeat(64),
    findings: [], coverage: { records: [], counts: {} }, limitations: [], exclusions: [], not_applicable: [], partial: false,
  })));
  await page.route("**/v1/projects/p1/scans/s1/status", (r) => r.fulfill(json(200, {
    ...scan, partial: false, started_at: scan.created_at, stages: [], agents: [], failure: null, report_available: true,
  })));
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/findings**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/reviews**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/coverage**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: false })));

}

const screens = [
  "/home",
  "/home/projects",
  "/models",
  "/profile",
  "/projects/p1/overview",
  "/projects/p1/intake",
  "/projects/p1/reviews",
  "/projects/p1/findings",
  "/projects/p1/scans/s1",
  "/projects/p1/evidence",
  "/projects/p1/coverage",
  "/settings",
];

type Violation = { id: string; impact: string; help: string; nodes: number; where: string };

async function audit(page: Page): Promise<Violation[]> {
  await page.addScriptTag({ path: axePath });
  return page.evaluate(async () => {
    const result = await (window as unknown as { axe: { run: (c: unknown) => Promise<{ violations: { id: string; impact: string | null; help: string; nodes: unknown[] }[] }> } }).axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    });
    return result.violations.map((v) => ({
      id: v.id,
      impact: v.impact ?? "none",
      help: v.help,
      nodes: v.nodes.length,
      where: v.nodes.map((n) => `${(n as { target: string[] }).target.join(" ")} ${(n as { html: string }).html.slice(0, 120)}`).join(" | "),
    }));
  });
}

for (const theme of ["light", "dark"] as const) {
  for (const path of screens) {
    test(`${path} has no serious axe violation in the ${theme} theme`, async ({ page }) => {
      await page.setViewportSize({ width: 1366, height: 900 });
      await page.addInitScript((t) => window.localStorage.setItem("tracex-theme", t), theme);
      await answered(page);
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      await expect(page.getByRole("main").getByRole("heading", { level: 1 }).first()).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      const violations = await audit(page);
      const failures = violations.filter(({ impact }) => impact === "serious" || impact === "critical");
      expect(failures.map((v) => `${v.id} (${v.impact}) ${v.nodes} nodes: ${v.help} [${v.where}]`)).toEqual([]);
    });
  }
}
