import { expect, test, type Page } from "@playwright/test";

const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const finding = (id: string, over: Record<string, unknown> = {}) => ({
  finding_id: id,
  occurrence_id: `o-${id}`,
  weakness_id: "WK-014",
  validation_state: "needs_review",
  observation_state: "observed",
  severity: "high",
  priority: "P1",
  confidence: "medium",
  score: 62.5,
  evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
  ...over,
});

/** One finished review with two pages of findings, answered by route interception. */
async function review(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) =>
    r.fulfill(json(200, { items: [{ scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null }], next_cursor: null })),
  );
  await page.route("**/v1/projects/p1/scans/s1/findings**", (r) => {
    const cursor = new URL(r.request().url()).searchParams.get("cursor");
    return r.fulfill(json(200, cursor === "cur-2"
      ? { items: [finding("f2", { weakness_id: "WK-016", validation_state: "validated" })], next_cursor: null, scan_state: "completed" }
      : { items: [finding("f1")], next_cursor: "cur-2", scan_state: "completed" }));
  });
}

test("reads a review's findings, filters them and asks for the next page", async ({ page }) => {
  await review(page);
  await page.goto("/projects/p1/findings");

  await expect(page.getByRole("heading", { name: "Findings" })).toBeVisible();
  await expect(page.getByText("WK-014")).toBeVisible();
  await expect(page.getByText(/Review s1 · 1 finding/)).toBeVisible();

  await page.getByLabel("Show").selectOption("validated");
  await expect(page.getByText("WK-014")).toHaveCount(0);
  await expect(page.getByText(/No finding of this review has that validation state/)).toBeVisible();

  await page.getByLabel("Show").selectOption("all");
  await page.getByRole("button", { name: "Load more findings" }).click();
  await expect(page.getByText("WK-016")).toBeVisible();
  await expect(page.getByRole("button", { name: "Load more findings" })).toHaveCount(0);
});

test("keeps the chosen review in the address", async ({ page }) => {
  await review(page);
  await page.goto("/projects/p1/findings?review=s1");
  await expect(page.getByLabel("Review")).toHaveValue("s1");
  await expect(page.getByText("WK-014")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Review")).toHaveValue("s1");
  await expect(page.getByText("WK-014")).toBeVisible();
});
