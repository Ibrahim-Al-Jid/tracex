import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * The real-model journey (B7): the same path as model-scan.real.spec.ts, but with a connection to a real provider
 * instead of the offline `fake` one. It is prepared here and NOT run by this repository's CI, which has no provider
 * key. The person running it supplies the key through the environment; the spec never prints it, never writes it to a
 * file and types it only into the API key field of a throwaway account.
 *
 *   TRACEX_REAL_MODEL_KEY=...  TRACEX_REAL_MODEL_PROVIDER=openrouter  npm run test:e2e:real -- model-journey
 *
 * A run with a key must show the model was called. TRACEX_REAL_MODEL_ALLOW_ZERO_CALLS=1 is the explicit no-key mode
 * that lets a run finish on zero calls, for a check of the page rather than of the model path.
 *
 * Steps to run it, what it proves and what it does not are in docs/foundation/real-model-journey.md.
 */
const key = process.env.TRACEX_REAL_MODEL_KEY ?? "";
const provider = process.env.TRACEX_REAL_MODEL_PROVIDER ?? "openrouter";
const allowZeroCalls = process.env.TRACEX_REAL_MODEL_ALLOW_ZERO_CALLS === "1";

test.skip(key === "", "TRACEX_REAL_MODEL_KEY is not set, so the real-model journey does not run");

let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "real-model");
});

test("verifies a real provider connection, pins it to a scan and opens a report that records the model use", async ({ page }) => {
  test.setTimeout(600_000);
  await signInAs(page, email);

  await page.getByRole("button", { name: "Account" }).click();
  await page.getByRole("menuitem", { name: "Settings" }).click();
  // The provider is a choice of what the deployment serves, not a text field.
  await page.getByLabel("Provider").selectOption(provider);
  await page.getByLabel("API key", { exact: true }).fill(key);
  await page.getByRole("button", { name: "Add connection" }).click();
  await expect(page.getByLabel("API key", { exact: true })).toHaveValue("");
  await expect(page.getByRole("listitem").filter({ hasText: "ready" })).toBeVisible({ timeout: 60_000 });
  // Code sharing stays off: this journey proves the call path, not the sending of source. It has its own address now.
  await page.getByRole("link", { name: "Code sharing" }).click();
  await expect(page.getByLabel("Send source code to the model")).not.toBeChecked();

  await page.getByRole("link", { name: "Home" }).first().click();
  await createProject(page, "e2e-real-model");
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

  const openResults = page.getByRole("link", { name: /Open results/ });
  await expect(openResults).toBeVisible({ timeout: 480_000 });
  await openResults.click();
  await expect(page.getByRole("heading", { name: "Model use" })).toBeVisible();
  // The report names the provider that was pinned, and it has to say the model was called. A key was set and the
  // connection is ready, so a report that records no call did not exercise the model path: that is a failed journey,
  // not a green one that proves nothing. Only the explicit no-key mode may finish on zero calls.
  const modelUse = page.locator("#model-h + p");
  await expect(modelUse).toBeVisible();
  const line = (await modelUse.textContent()) ?? "";
  const match = new RegExp(`${provider} \\(.*\\): (\\d+) calls?`).exec(line);
  expect(match, `the Model use line records no call count: "${line}"`).not.toBeNull();
  const calls = Number(match?.[1]);
  if (calls === 0 && !allowZeroCalls) {
    throw new Error(
      `the report records 0 model calls for ${provider} with TRACEX_REAL_MODEL_KEY set, so this run did not exercise ` +
        "the model path. Either the review sent nothing to the model, or the call was refused: read the coverage " +
        "records and the limitations on the report before recording this run as anything. " +
        "TRACEX_REAL_MODEL_ALLOW_ZERO_CALLS=1 is for a deliberate no-key-mode check, which proves the page and not " +
        "the model.",
    );
  }
});
