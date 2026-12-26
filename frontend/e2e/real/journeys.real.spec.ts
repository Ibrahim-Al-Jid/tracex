import { type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { API, BASE, PASSWORD, expect, signInAs, test } from "./support";

/**
 * Phase 1 journeys against a real API, a real database and a real worker. The mock suite in `e2e/journeys.spec.ts`
 * stays for fast feedback; this one proves the screens against the contracts the backend actually serves, including
 * the full path from an uploaded archive to the report it produced.
 */
const ARCHIVE = fileURLToPath(new URL("../fixtures/express-app.zip", import.meta.url));
const FILE_INPUT = 'input[type="file"]';

// One account for the run, so the journeys do not fight over project names.
const email = `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.test`;

test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }) => {
  const res = await request.post(`${API}/auth/register`, {
    headers: { Origin: BASE },
    data: { email, password: PASSWORD },
  });
  expect(res.status(), await res.text()).toBe(201);
});

// The sign-in itself is the shared one, so these five tests spend one login token between them instead of five.
async function signIn(page: Page) {
  await signInAs(page, email);
}

/**
 * Names a new project. This file carries its own helpers rather than importing them, so it repeats the rule
 * `support.ts` applies: the form is open on an account with no projects and behind an action once the list has loaded,
 * so this waits for whichever appears before deciding which one to use.
 */
async function openProjectForm(page: Page) {
  const name = page.getByLabel("Project name");
  const opener = page.getByRole("button", { name: "Add project" });
  await expect(name.or(opener).first()).toBeVisible();
  if (await name.count() === 0) {
    await opener.click();
  }
  await name.fill("");
}

test("signs in and lands on the projects screen", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("main").getByText(/Welcome/)).toBeVisible();
});

test("creates a project and lands on its workspace", async ({ page }) => {
  await signIn(page);
  await openProjectForm(page);
  await page.getByLabel("Project name").fill("e2e-workspace");
  await page.getByRole("button", { name: "Create project" }).click();
  // Creating a project opens it, so the workspace is the next screen, not the list.
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+\/intake\/source$/);
  await expect(page.getByRole("heading", { name: "Input" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Upload source" })).toBeVisible();
});

test("uploads an archive, runs the review and reads the report it produced", async ({ page }) => {
  await signIn(page);
  await page.goto("/projects");
  await page.getByRole("main").getByRole("link", { name: "e2e-workspace" }).click();
  await expect(page.getByRole("heading", { name: "e2e-workspace" })).toBeVisible();

  await page.getByRole("link", { name: "Input", exact: true }).click();
  await page.setInputFiles(FILE_INPUT, ARCHIVE);
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();

  await page.getByRole("button", { name: "Start review" }).click();
  // Substring matching made "Scan" match the overview's "Scans" heading, so this asserts the review screen exactly.
  await expect(page.getByRole("heading", { name: /^Review( in progress)?$/ })).toBeVisible();

  // The worker runs the real pipeline: ingest, static analysis, report.
  const openResults = page.getByRole("link", { name: /Open results/ });
  await expect(openResults).toBeVisible({ timeout: 180_000 });
  await openResults.click();

  // Results are one screen: the stored report and its findings, at the review's own address.
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Coverage" })).toBeVisible();
  const coverageRows = page.getByRole("region", { name: "Coverage" }).locator("tbody tr");
  await expect(coverageRows.first()).toBeVisible();
  const rowCount = await coverageRows.count();
  expect(rowCount).toBeGreaterThan(0);

  // The export is the stored report, not a second rendering of it.
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: /Export JSON/ }).click();
  const download = await downloadPromise;
  const path = await download.path();
  const exported = JSON.parse(readFileSync(path, "utf8"));
  expect(exported.format).toBe("tracex-export-5");
  expect(exported.report.coverage.records.length).toBe(rowCount);

  const pdfDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export PDF" }).click();
  const pdf = await pdfDownload;
  expect(pdf.suggestedFilename()).toMatch(/^tracex-[0-9a-f-]+\.pdf$/);
  expect(readFileSync(await pdf.path()).subarray(0, 5).toString("ascii")).toBe("%PDF-");

  // The SARIF export, against the same real review: the route that landed in #381, the bytes it served, and the name it
  // chose. It is asserted here rather than in a spec of its own because this journey already has a real report open, and
  // a second scan would spend minutes of the job to reach the same state. The row the route records in `exports` is not
  // asserted: no route lists those rows, so the browser cannot see one, and claiming otherwise would be a claim about a
  // table this suite cannot read.
  const reviewId = /\/reviews\/([0-9a-f-]+)$/.exec(page.url())?.[1];
  expect(reviewId, "the review address names the review being exported").toBeTruthy();
  const sarifDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export SARIF" }).click();
  const sarif = await sarifDownload;
  // The route names the file after the review it came from, so the name is evidence that this file is this review's.
  expect(sarif.suggestedFilename()).toBe(`tracex-${reviewId}.sarif`);
  const document = JSON.parse(readFileSync(await sarif.path(), "utf8")) as {
    version?: string; runs?: { tool?: { driver?: { name?: string } }; invocations?: { properties?: { scanId?: string } }[] }[];
  };
  expect(document.version).toBe("2.1.0");
  expect(document.runs?.[0]?.tool?.driver?.name).toBe("TraceX");
  // The document says which review it is, in its own words: the same id the address and the file name carry.
  expect(document.runs?.[0]?.invocations?.[0]?.properties?.scanId).toBe(reviewId);

  // Reload parity: the same stored report comes back.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(coverageRows).toHaveCount(rowCount);
});

test("sends an expired session back to sign-in", async ({ page }) => {
  await signIn(page);
  // Sign out moved into the account menu, so it is opened the way a person opens it.
  await page.getByRole("button", { name: "Account" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await page.goto("/projects");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
});

test("rejects a non-zip archive before uploading", async ({ page }) => {
  await signIn(page);
  await page.goto("/projects");
  await page.getByRole("main").getByRole("link", { name: "e2e-workspace" }).click();
  await page.getByRole("link", { name: "Input", exact: true }).click();
  await page.setInputFiles(FILE_INPUT, {
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not an archive"),
  });
  await expect(page.getByText("Upload a .zip archive. Other file types are not accepted.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload archive" })).toBeDisabled();
});
