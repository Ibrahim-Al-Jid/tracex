import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const finished = {
  scan_id: "s1", state: "completed", message: "The review finished.", partial: false,
  started_at: "2026-12-03T10:00:00Z", ended_at: "2026-12-03T10:05:00Z", failure: null, report_available: true,
  agents: [], stages: [],
};

/** One review whose tools did and did not keep their output. */
async function review(page: Page, outputRequests: string[]) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans/s1/status", (r) => r.fulfill(json(200, finished)));
  await page.route("**/v1/projects/p1/scans/s1/tools", (r) => r.fulfill(json(200, {
    items: [
      { tool_run_id: "tr-1", tool_id: "semgrep", tool_version: "1.99.0", state: "completed", raw_available: true, created_at: "2026-12-03T10:01:00Z" },
      { tool_run_id: "tr-2", tool_id: "osv-scanner", tool_version: "2.7.1", state: "completed", raw_available: false, created_at: "2026-12-03T10:01:00Z" },
    ],
  })));
  // Every output request is recorded, whichever run it names: a test that only watches tr-1 would pass while the screen
  // asked for tr-2, or asked for everything on load.
  await page.route("**/v1/projects/p1/scans/s1/tools/*/output", (r) => {
    outputRequests.push(r.request().url());
    return r.fulfill({ status: 200, contentType: "text/plain", body: "<script>alert(1)</script>\nfindings: 0\n" });
  });
}

test("a tool run shows its output as text, and one whose output expired says so", async ({ page }) => {
  const outputRequests: string[] = [];
  await review(page, outputRequests);
  await page.goto("/projects/p1/scans/s1");

  const tools = page.getByRole("region", { name: "Tools" });
  await expect(tools.getByText("semgrep")).toBeVisible();
  await expect(tools.getByText("1.99.0")).toBeVisible();
  await expect(tools.getByText("No raw output is kept for this run.")).toBeVisible();
  // Nothing has been asked for yet: the list says what exists, the output is read on demand.
  expect(outputRequests).toEqual([]);

  await tools.getByRole("button", { name: "Show the output" }).click();
  // The run that was opened is the one asked for, and only it.
  await expect.poll(() => outputRequests).toHaveLength(1);
  expect(outputRequests[0]).toContain("/tools/tr-1/output");
  const pre = tools.locator("pre");
  await expect(pre).toContainText("<script>alert(1)</script>");
  await expect(pre).toContainText("findings: 0");
  // The bytes are text: nothing in them became an element.
  await expect(tools.locator("pre script")).toHaveCount(0);
});
