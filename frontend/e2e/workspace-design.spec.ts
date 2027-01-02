import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const secondProject = { ...project, id: "p2", name: "Beta", created_at: "2026-12-02T09:14:00Z" };
const oldScan = { scan_id: "s1", state: "completed", message: "", ended_at: "2026-12-01T10:00:00Z" };
const newScan = { ...oldScan, scan_id: "s2", ended_at: "2026-12-02T10:00:00Z" };
const liveScan = { ...newScan, state: "running", ended_at: null, partial: false, report_available: false, stages: [], agents: [] };
const report = {
  scan_id: "s1", run_id: "r1", schema_version: "report-1", status: "completed", generated_at: oldScan.ended_at,
  snapshot_digest: "a".repeat(64), findings: [], coverage: { records: [], counts: {} },
  partial: false, limitations: [], exclusions: [], not_applicable: [],
};
const list = (items: object[] = []) => ({ items, next_cursor: null });
// A SARIF document the way the route serves one: bytes to save, named after the review they came from.
const sarif = JSON.stringify({ version: "2.1.0", runs: [{ tool: { driver: { name: "tracex" } }, results: [] }] }, null, 2);

async function workspace(page: Page, expireOnPdf = false) {
  let cancellations = 0;
  let expired = false;
  await page.route("**/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (path === "/v1/session" && expired) {
      await route.fulfill({ status: 401, json: { code: "unauthenticated" } });
      return;
    }
    if (path === "/v1/projects/p1/scans/s2/cancel" && method === "POST") {
      cancellations += 1;
      await route.fulfill({ json: { state: "cancelled" } });
      return;
    }
    if (path === "/v1/projects/p1/scans/s1/report.pdf") {
      expect(route.request().headers().accept).toBe("application/pdf");
      if (expireOnPdf) {
        expired = true;
        await route.fulfill({ status: 401, json: { code: "unauthenticated" } });
        return;
      }
      await route.fulfill({ contentType: "application/pdf", body: "%PDF-1.4\n% synthetic report\n%%EOF" });
      return;
    }
    if (path === "/v1/projects/p1/scans/s1/report.sarif") {
      expect(route.request().headers().accept).toBe("application/sarif+json");
      await route.fulfill({
        status: 200,
        headers: {
          "Content-Type": "application/sarif+json",
          "Content-Disposition": 'attachment; filename="tracex-r-42.sarif"',
        },
        body: sarif,
      });
      return;
    }
    const payload: Record<string, unknown> = {
      "/v1/session": { account_id: "a1", csrf_token: "synthetic-token" },
      "/v1/account": { id: "a1", name: "Sample User", username: "sample", email: "sample@example.test", created_at: project.created_at, default_model: null },
      "/v1/projects": list([project, secondProject]),
      "/v1/projects/p1": project,
      "/v1/projects/p1/scans": list([oldScan, newScan]),
      "/v1/projects/p1/scans/s1/report": report,
      "/v1/projects/p1/scans/s2/status": cancellations ? { ...liveScan, state: "cancelled" } : liveScan,
      "/v1/account/code-sharing": { share_code_with_models: false },
      "/v1/model-connections/providers": { items: ["openrouter"] },
    };
    await route.fulfill({ json: payload[path] ?? list() });
  });
  return () => cancellations;
}

test("a PDF request detects an expired session and returns to sign-in", async ({ page }) => {
  await workspace(page, true);
  await page.goto("/projects/p1/reviews/s1");
  await page.getByRole("button", { name: "Export PDF" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in", exact: true })).toBeVisible();
});

test("projects and models have direct navigation and the old models URL still opens its settings", async ({ page }) => {
  await workspace(page);
  await page.goto("/home");
  const nav = page.getByRole("navigation", { name: "Primary" });
  await nav.getByRole("link", { name: "Projects" }).click();
  await expect(page).toHaveURL(/\/home\/projects$/);
  await expect(nav.getByRole("link", { name: "Projects" })).toHaveAttribute("aria-current", "page");
  const projects = page.getByRole("list", { name: "Active projects" });
  await expect(projects.getByRole("link").first()).toContainText("Beta");
  // One select component everywhere, and it is a native one: the screen is driven the way a reader drives it, by
  // choosing the option, not by opening a listbox that only one screen used to have.
  await page.getByRole("combobox", { name: "Sort projects" }).selectOption({ label: "Name A–Z" });
  await expect(projects.getByRole("link").first()).toContainText("Alpha");
  await page.getByRole("searchbox", { name: "Search projects" }).fill("beta");
  await expect(projects.getByRole("link")).toHaveCount(1);
  await expect(projects.getByRole("link")).toContainText("Beta");

  await nav.getByRole("link", { name: "Models" }).click();
  await expect(page).toHaveURL(/\/models$/);
  await expect(page.getByRole("heading", { name: "Models", exact: true })).toBeVisible();
  await page.goto("/settings/models");
  await expect(page.getByRole("heading", { name: "Model connections" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Models" })).toHaveAttribute("aria-current", "page");
});

test("the selected older assessment survives section changes and exports its own PDF", async ({ page }) => {
  await workspace(page);
  await page.goto("/projects/p1/reviews/s1");
  const sections = page.getByRole("navigation", { name: "Project sections" });
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export PDF" }).click();
  expect((await downloading).suggestedFilename()).toBe("tracex-s1.pdf");

  await sections.getByRole("link", { name: "Evidence", exact: true }).click();
  await expect(page).toHaveURL(/\/evidence\?review=s1$/);
  await sections.getByRole("link", { name: "Coverage", exact: true }).click();
  await expect(page).toHaveURL(/\/coverage\?review=s1$/);
  await page.reload();
  await expect(sections.getByRole("link", { name: "Findings" })).toHaveAttribute("href", "/projects/p1/reviews/s1");
  await page.goBack();
  await expect(page).toHaveURL(/\/evidence\?review=s1$/);
  await sections.getByRole("link", { name: "Project settings" }).click();
  await expect(page).toHaveURL(/\/settings\?review=s1$/);
});

test("dismissing scan cancellation leaves the worker alone", async ({ page }) => {
  const cancellations = await workspace(page);
  await page.goto("/projects/p1/scans/s2");
  const cancel = page.getByRole("button", { name: "Cancel scan" });
  await cancel.click();
  const popup = page.getByRole("alertdialog", { name: "Cancel this scan?" });
  await expect(popup.getByRole("button", { name: "Keep reviewing" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(popup).toHaveCount(0);
  expect(cancellations()).toBe(0);
  await expect(cancel).toBeFocused();

  await cancel.click();
  await popup.getByRole("button", { name: "Confirm cancellation" }).click();
  await expect(popup).toHaveCount(0);
  await expect(cancel).toHaveCount(0);
  expect(cancellations()).toBe(1);
});

test("the SARIF export saves the file the server names, with the bytes it sent", async ({ page }) => {
  await workspace(page);
  await page.goto("/projects/p1/reviews/s1");

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export SARIF" }).click();
  const file = await downloading;

  // The name the header asked for, not one the screen made up, and the document as served rather than a re-encoding.
  expect(file.suggestedFilename()).toBe("tracex-r-42.sarif");
  expect(JSON.parse(readFileSync(await file.path(), "utf8"))).toEqual(JSON.parse(sarif));
});
