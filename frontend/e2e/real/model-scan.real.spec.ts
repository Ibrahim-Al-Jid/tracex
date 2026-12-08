import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * A scan that names a model connection, run by the real worker (B7). The connection uses the `fake` provider, which
 * verifies offline, so the journey proves the pinned id travels from the picker through the API to a finished run
 * and a stored report, with code sharing left off. It does not prove a real provider call.
 */
let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "model-scan");
});

test("runs a scan pinned to a ready connection and opens its report", async ({ page }) => {
  test.setTimeout(240_000);
  await signInAs(page, email);

  await page.getByRole("button", { name: "Account" }).click();
  await page.getByRole("menuitem", { name: "Settings" }).click();
  // The form starts on no provider and offers only what the deployment serves, so the offline one is chosen here.
  await page.getByLabel("Provider").selectOption("fake");
  await page.getByLabel("API key", { exact: true }).fill("sk-e2e-0123456789");
  await page.getByRole("button", { name: "Add connection" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "ready" })).toBeVisible();
  // Code sharing is checked where it lives now, and it has to be off for this journey.
  await page.getByRole("link", { name: "Code sharing" }).click();
  await expect(page.getByLabel("Send source code to the model")).not.toBeChecked();

  await page.getByRole("link", { name: "Home" }).first().click();
  await createProject(page, "e2e-model-scan");
  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();

  const scanRequest = page.waitForRequest((r) => r.method() === "POST" && /\/v1\/projects\/[^/]+\/scans$/.test(r.url()));
  await page.getByLabel("Model connection").selectOption({ index: 1 });
  await page.getByLabel("Model", { exact: true }).selectOption({ index: 1 });
  await page.getByRole("button", { name: "Start review" }).click();
  const body = (await scanRequest).postDataJSON() as { model_connection_id: string | null };
  expect(body.model_connection_id).toMatch(/^[0-9a-f-]{36}$/);

  // A running review says what it is doing: the heading is the state, not the word "Scan".
  await expect(page.getByRole("heading", { name: /^Review( in progress)?$/ })).toBeVisible();
  const openResults = page.getByRole("link", { name: /Open results/ });
  await expect(openResults).toBeVisible({ timeout: 180_000 });
  await openResults.click();
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Coverage" })).toBeVisible();
  // What the stored report says about the checks that had nothing to look at and about the model that was pinned.
  await expect(page.getByRole("heading", { name: "Not applicable" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Model use" })).toBeVisible();
  await expect(page.getByText(/fake \(fake-small\): \d+ calls?/)).toBeVisible();
});
