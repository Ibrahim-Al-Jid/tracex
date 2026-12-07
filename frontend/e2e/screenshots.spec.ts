import { expect, test, type Page } from "@playwright/test";

/**
 * Pixel baselines for the signed-in screens, at the two widths the plan names (1366 and 1440) in both themes.
 * A unit test can prove a class is on an element; only the picture proves the page still looks like a page.
 * The API is answered here, so the baselines do not depend on a backend being up.
 *
 * The baselines are generated on the CI runner image, so the machine that checks them is the machine that made them.
 * When that image changes, regenerate them there. Do not loosen the threshold to make a local run pass: a local run
 * rasterises the same font about 0.2-0.3% differently, and a tolerance that big would hide real defects (a disabled
 * label at low contrast measured 0.24%). Defects that need a name are asserted in defects.spec.ts instead.
 */
const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = {
  scan_id: "s2", project_id: "p1", state: "completed", message: "The review finished.",
  created_at: "2026-12-02T09:00:00Z", started_at: "2026-12-02T09:00:00Z", ended_at: "2026-12-02T09:20:00Z",
  partial: false, report_available: true, stages: [], agents: [],
};
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s2", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 0, skipped: 0 }, records: [] }, not_applicable: [], findings: [],
};

async function answered(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s2/status", (r) => r.fulfill(json(200, scan)));
  await page.route("**/v1/projects/p1/scans/s2", (r) => r.fulfill(json(200, scan)));
  await page.route("**/v1/projects/p1/scans/s2/report", (r) => r.fulfill(json(200, report)));
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter"] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: false })));
}

const screens: [string, string][] = [
  ["projects", "/projects"],
  ["overview", "/projects/p1/overview"],
  ["reviews", "/projects/p1/reviews"],
  ["results", "/projects/p1/reviews/s2"],
  ["scan", "/projects/p1/scans/s2"],
  ["evidence", "/projects/p1/evidence"],
  ["coverage", "/projects/p1/coverage"],
  ["settings", "/settings/models"],
  ["settings-code-sharing", "/settings/code-sharing"],
  ["profile", "/profile"],
];

for (const width of [1366, 1440]) {
  for (const theme of ["light", "dark"] as const) {
    test.describe(`${width} ${theme}`, () => {
      test.use({ viewport: { width, height: 900 }, colorScheme: theme });

      for (const [name, path] of screens) {
        test(`${name}`, async ({ page }) => {
          await answered(page);
          await page.goto(path);
          // The header is on every signed-in screen; if it is missing the picture would be of an error page.
          await expect(page.locator(".tx-page-header")).toBeVisible();
          // The overview's upload button is disabled until a file is chosen; the picture must show that state,
          // not an enabled button whose colours we then judge.
          if (name === "overview") {
            await expect(page.getByRole("button", { name: "Upload archive" })).toBeDisabled();
          }
          await expect(page).toHaveScreenshot(`${name}-${width}-${theme}.png`, {
            fullPage: true,
            animations: "disabled",
            caret: "hide",
          });
        });
      }
    });
  }
}
