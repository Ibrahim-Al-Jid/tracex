import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, registerAccount, signInAs } from "./support";

/**
 * The real-model journey (B7): the same path as model-scan.real.spec.ts, but with a connection to a real provider
 * instead of the offline `fake` one. It is prepared here and NOT run by this repository's CI, which has no provider
 * key. The person running it supplies the key through the environment; the spec never prints it, never writes it to a
 * file and types it only into the API key field of a throwaway account.
 *
 *   TRACEX_REAL_MODEL_KEY=...  TRACEX_REAL_MODEL_PROVIDER=openrouter  npm run test:e2e:real -- model-journey
 *
 * Steps to run it, what it proves and what it does not are in docs/foundation/real-model-journey.md.
 */
const key = process.env.TRACEX_REAL_MODEL_KEY ?? "";
const provider = process.env.TRACEX_REAL_MODEL_PROVIDER ?? "openrouter";

test.skip(key === "", "TRACEX_REAL_MODEL_KEY is not set, so the real-model journey does not run");

let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "real-model");
});

test("verifies a real provider connection, pins it to a scan and opens a report that records the model use", async ({ page }) => {
  test.setTimeout(600_000);
  await signInAs(page, email);

  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Provider").fill(provider);
  await page.getByLabel("API key", { exact: true }).fill(key);
  await page.getByRole("button", { name: "Add connection" }).click();
  await expect(page.getByLabel("API key", { exact: true })).toHaveValue("");
  await page.getByRole("button", { name: `Verify ${provider} connection` }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "ready" })).toBeVisible({ timeout: 60_000 });
  // Code sharing stays off: this journey proves the call path, not the sending of source.
  await expect(page.getByLabel("Send source code to the model")).not.toBeChecked();

  await page.getByRole("link", { name: "Projects" }).first().click();
  await createProject(page, "e2e-real-model");
  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });

  const scanRequest = page.waitForRequest((r) => r.method() === "POST" && /\/v1\/projects\/[^/]+\/scans$/.test(r.url()));
  await page.getByLabel("Model connection").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Start scan" }).click();
  const body = (await scanRequest).postDataJSON() as { model_connection_id: string | null };
  expect(body.model_connection_id).toMatch(/^[0-9a-f-]{36}$/);

  const openReport = page.getByRole("link", { name: /Open report/ });
  await expect(openReport).toBeVisible({ timeout: 480_000 });
  await openReport.click();
  await expect(page.getByRole("heading", { name: "Model use" })).toBeVisible();
  // The report names the provider that was pinned. Whether the count is above zero depends on what the review sends to a
  // model today, so the spec checks the line is there and the runner reads the number (see the runbook).
  await expect(page.getByText(new RegExp(`${provider} \\(.+\\): \\d+ calls?`))).toBeVisible();
});
