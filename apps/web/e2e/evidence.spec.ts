import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const DIGEST = "9f2c".repeat(16);
const evidence = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  source_kind: "repository_file",
  locator: { path: "server/app.js", start_line: 6, end_line: 9 },
  content_digest: DIGEST,
  ...over,
});
const finding = {
  finding_id: "f1",
  occurrence_id: "o-f1",
  weakness_id: "WK-014",
  validation_state: "needs_review",
  observation_state: "observed",
  severity: "high",
  priority: "P1",
  confidence: "medium",
  score: 62.5,
  evidence: [{ id: "e1", locator: { path: "server/app.js", start_line: 6 }, content_digest: DIGEST, source_kind: "repository_file" }],
};

/** One finished review with two pages of evidence, answered by route interception. */
async function review(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) =>
    r.fulfill(json(200, { items: [{ scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null }], next_cursor: null })),
  );
  await page.route("**/v1/projects/p1/scans/s1/report", (r) => r.fulfill(json(200, report)));
  await page.route("**/v1/projects/p1/scans/s1/findings**", (r) =>
    r.fulfill(json(200, { items: [finding], next_cursor: null, scan_state: "completed" })),
  );
  await page.route("**/v1/projects/p1/scans/s1/evidence**", (r) => {
    const url = new URL(r.request().url());
    const single = url.pathname.match(/\/evidence\/([^/]+)$/);
    if (single) return r.fulfill(json(200, evidence(decodeURIComponent(single[1] ?? ""))));
    return r.fulfill(json(200, url.searchParams.get("cursor") === "cur-2"
      ? { items: [evidence("e2", { source_kind: "package_manifest", locator: { path: "package.json", package: "lodash" } })], next_cursor: null }
      : { items: [evidence("e1")], next_cursor: "cur-2" }));
  });
}

const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "9f2c".repeat(16), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 0, skipped: 0 }, records: [] }, not_applicable: [], findings: [],
};

test("walks from a review's findings into its evidence and opens a row", async ({ page }) => {
  await review(page);
  await page.goto("/projects/p1/reviews/s1");

  await page.getByRole("link", { name: "Browse all evidence of this review" }).click();
  await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
  await expect(page).toHaveURL(/\/projects\/p1\/evidence\?review=s1$/);
  await expect(page.getByText("server/app.js, lines 6-9")).toBeVisible();

  await page.getByRole("button", { name: "Open evidence e1" }).click();
  const panel = page.getByRole("region", { name: "Selected evidence" });
  await expect(panel.getByText(DIGEST)).toBeVisible();
  // The open row is in the address, so a reload shows the same row.
  await expect(page).toHaveURL(/evidence=e1/);
  await page.reload();
  await expect(page.getByRole("region", { name: "Selected evidence" }).getByText(DIGEST)).toBeVisible();

  await page.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("region", { name: "Selected evidence" })).toHaveCount(0);

  await page.getByRole("button", { name: "Load more evidence" }).click();
  await expect(page.getByText("package.json (package: lodash)")).toBeVisible();
  await expect(page.getByRole("button", { name: "Load more evidence" })).toHaveCount(0);
});

test("reaches the explorer from the keyboard alone", async ({ page }) => {
  await review(page);
  await page.goto("/projects/p1/evidence?review=s1");

  // The list mock gives this row a start and an end line, so it reads as a range.
  await expect(page.getByText("server/app.js, lines 6-9")).toBeVisible();
  const open = page.getByRole("button", { name: "Open evidence e1" });
  await open.focus();
  await page.keyboard.press("Enter");

  await expect(page.getByRole("heading", { name: "Selected evidence" })).toBeFocused();
  await expect(page.getByRole("region", { name: "Selected evidence" }).getByText(DIGEST)).toBeVisible();
  // Closing puts focus back on the row it came from, so the keyboard user is not dropped at the top of the page.
  await page.getByRole("button", { name: "Close" }).focus();
  await page.keyboard.press("Enter");
  await expect(open).toBeFocused();
});

test("closes the selected evidence when another review is chosen", async ({ page }) => {
  await review(page);
  await page.route("**/v1/projects/p1/scans", (route) => route.fulfill(json(200, {
    items: [
      { scan_id: "s1", state: "completed", ended_at: "2026-12-03T10:20:00Z" },
      { scan_id: "s2", state: "completed", ended_at: "2026-12-05T10:20:00Z" },
    ],
    next_cursor: null,
  })));
  await page.route("**/v1/projects/p1/scans/s2/evidence", (route) => route.fulfill(json(200, {
    items: [evidence("e2", { locator: { path: "next/source.js" } })],
    next_cursor: null,
  })));
  await page.goto("/projects/p1/evidence?review=s1&evidence=e1");
  await expect(page.getByRole("region", { name: "Selected evidence" }).getByText(DIGEST)).toBeVisible();

  await page.getByLabel("Review", { exact: true }).selectOption("s2");
  await expect(page).toHaveURL(/evidence\?review=s2$/);
  await expect(page.getByRole("region", { name: "Selected evidence" })).toHaveCount(0);
  await expect(page.getByText("next/source.js", { exact: true })).toBeVisible();
});
