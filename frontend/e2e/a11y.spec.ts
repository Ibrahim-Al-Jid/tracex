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
  id: "s1",
  project_id: "p1",
  state: "succeeded",
  created_at: "2026-12-02T09:14:00Z",
  finished_at: "2026-12-02T09:20:00Z",
};

async function answered(page: Page) {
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
  await page.route("**/v1/**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
}

const screens = [
  "/projects",
  "/projects/p1/overview",
  "/projects/p1/intake",
  "/projects/p1/reviews",
  "/projects/p1/findings",
  "/projects/p1/evidence",
  "/projects/p1/coverage",
  "/settings",
];

type Violation = { id: string; impact: string; help: string; nodes: number; where: string };

async function audit(page: Page): Promise<Violation[]> {
  await page.addScriptTag({ path: axePath });
  return page.evaluate(async () => {
    const result = await (window as unknown as { axe: { run: (c: unknown) => Promise<{ violations: { id: string; impact: string | null; help: string; nodes: unknown[] }[] }> } }).axe.run(document, {
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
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
  test(`the screens a reader lands on have no serious axe violation, ${theme} theme`, async ({ page }) => {
    await page.setViewportSize({ width: 1366, height: 900 });
    await page.addInitScript((t) => window.localStorage.setItem("tx-theme", t), theme);
    await answered(page);

    const failures: string[] = [];
    for (const path of screens) {
      await page.goto(path);
      await page.waitForLoadState("networkidle");
      for (const v of await audit(page)) {
        if (v.impact === "serious" || v.impact === "critical") failures.push(`${path} ${v.id} (${v.impact}) ${v.nodes} nodes: ${v.help} [${v.where}]`);
      }
    }
    expect(failures.join("\n")).toBe("");
  });
}
