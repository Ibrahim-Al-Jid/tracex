import { expect, test, type Page } from "@playwright/test";

/**
 * One field for everything: Cmd/Ctrl+K has to reach a finding of the review the reader is in, not only the project list,
 * and Enter has to land on that finding inside its own review.
 */
const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s2", state: "completed", message: "The review finished.", ended_at: "2026-12-02T09:00:00Z" };
const finding = {
  finding_id: "f1",
  occurrence_id: "o1",
  weakness_id: "WK-014",
  priority: "P1",
  severity: "high",
  confidence: "high",
  validation_state: "validated",
  observation_state: "present",
  score: 7,
  evidence: [],
};

async function answered(page: Page) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [scan], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s2/status", (r) => r.fulfill(json(200, { ...scan, stages: [], agents: [] })));
  await page.route("**/v1/projects/p1/scans/s2/findings", (r) => r.fulfill(json(200, { items: [finding], next_cursor: null })));
  await page.route("**/v1/projects/p1/scans/s2/findings/f1", (r) => r.fulfill(json(200, finding)));
  await page.route("**/v1/projects/p1/scans/s2/report", (r) =>
    r.fulfill(json(200, { artifact_version_id: "av1", findings: [], coverage: { counts: {}, records: [] } })),
  );
  await page.route("**/v1/projects/p1/artifacts/av1/inventory", (r) =>
    r.fulfill(json(200, {
      artifact_version_id: "av1",
      exclusions: [],
      items: [{ digest: "d1", eligible_capabilities: ["CAP-WK-014-express-session"], language: "js", parse_state: "parsed", path: "src/session.js" }],
      next_cursor: null,
      snapshot: null,
    })),
  );
  await page.route("**/v1/projects/p1/artifacts", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [] })));
}

test("opens a finding of the current review from the keyboard", async ({ page }) => {
  await answered(page);
  await page.goto("/projects/p1/overview");
  // Wait for the shell before using its keyboard: a key pressed before it mounts has nowhere to go.
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();

  await page.keyboard.press("ControlOrMeta+k");
  const field = page.getByLabel("Search TraceX");
  await expect(field).toBeFocused();

  // The groups the plan names are all there for a reader to see, not only after they guess the right word.
  await expect(page.getByRole("group", { name: "Findings" })).toBeVisible();
  await expect(page.getByRole("group", { name: "Files" })).toBeVisible();

  await page.keyboard.type("httponly");
  await page.keyboard.press("Enter");

  await expect(page).toHaveURL(/\/projects\/p1\/findings\/f1\?review=s2$/);
  await expect(page.getByRole("heading", { name: /HttpOnly/ })).toBeVisible();
});

test("dismisses with Escape and leaves the reader where they were", async ({ page }) => {
  await answered(page);
  await page.goto("/projects/p1/overview");
  await expect(page.getByRole("heading", { name: "Alpha" })).toBeVisible();

  await page.keyboard.press("ControlOrMeta+k");
  await expect(page.getByLabel("Search TraceX")).toBeFocused();
  await page.keyboard.press("Escape");

  await expect(page.getByLabel("Search TraceX")).toHaveCount(0);
  await expect(page).toHaveURL(/\/projects\/p1\/overview$/);
});
