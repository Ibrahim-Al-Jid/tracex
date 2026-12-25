import { createHash } from "node:crypto";
import { API, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * 3-F01: an OpenAPI document stored through the contract screen, proved by reading the stored version back from the API.
 *
 * The entry path is the Contract tab in Input: it carries the name field, creates the openapi asset as part of the
 * journey, and opens that new asset's contract address, where the document is uploaded. Nothing here is seeded - the
 * journey starts from a project with no openapi asset and reaches the upload only through the interface - and no
 * request is intercepted, because an intercepted client would prove the test's own mock rather than the server.
 *
 * The read-back is the assertion: the stored document is an artifact version of kind openapi for that asset, with the
 * digest of the bytes that were sent. The screen's own digest is checked against the same value, so a screen showing a
 * number the server never returned would fail here.
 */
const DOCUMENT = JSON.stringify({
  openapi: "3.1.0",
  info: { title: "Pets", version: "1.0.0" },
  paths: {},
});
const BYTES = Buffer.from(DOCUMENT);
const DIGEST = createHash("sha256").update(BYTES).digest("hex");

test.beforeAll(async ({ request }) => {
  const health = await request.get(`${API}/v1/health`).catch(() => null);
  if (health === null || !health.ok()) {
    throw new Error(
      `no API stack at ${API} (${health === null ? "unreachable" : `health answered ${health.status()}`}): the ` +
      "web-e2e-real job starts PostgreSQL, the API and a worker, and this journey needs a server to store the document",
    );
  }
});

test("a contract stored through the screen is an artifact version the API lists", async ({ page, request }) => {
  const email = await registerAccount(request, "contract");
  await signInAs(page, email);
  const projectId = await createProject(page, "Contract project");

  // The starting state the item is about: a project with no openapi asset, so the flow has to create one.
  const before = await page.request.get(`${API}/v1/projects/${projectId}/assets`);
  expect(before.ok()).toBe(true);
  const existing = (await before.json()).items as { kind: string }[];
  expect(existing.filter((asset) => asset.kind === "openapi")).toHaveLength(0);

  // The tab is clicked rather than deep-linked: the journey proves the navigation a reader takes, not only the form.
  await page.goto(`/projects/${projectId}/intake/source`);
  // `exact` because the project name in the breadcrumb also contains the word, and a substring match clicked that.
  await page.getByRole("link", { name: "Contract", exact: true }).click();
  await expect(page).toHaveURL(new RegExp("/intake/contract$"));
  await expect(page.getByRole("heading", { name: "Store an OpenAPI contract" })).toBeVisible();

  await page.getByLabel("What the asset is called").fill("pets-openapi.json");
  await page.getByRole("button", { name: "Create the asset" }).click();

  // Creating the asset carries the reader to that asset's contract address, which is where the upload lives.
  await expect(page).toHaveURL(/\/assets\/[0-9a-fA-F-]{36}\/contract$/);
  await expect(page.getByRole("heading", { name: "OpenAPI contract" })).toBeVisible();
  await expect(page.getByText("No contract stored yet")).toBeVisible();
  const assetId = new URL(page.url()).pathname.split("/").at(-2);

  await page.getByLabel("Label", { exact: true }).fill("v1");
  await page.getByLabel("OpenAPI document").setInputFiles({
    name: "pets.json", mimeType: "application/json", buffer: BYTES,
  });
  await page.getByRole("button", { name: "Store contract" }).click();

  // The screen's half: the answer the server gave, as the screen shows it.
  await expect(page.getByRole("heading", { name: "Stored contract" })).toBeVisible();
  await expect(page.getByText(DIGEST)).toBeVisible();

  // And the server's half: the version exists in the project's artifacts, for this asset, with those bytes.
  await expect
    .poll(async () => {
      const response = await page.request.get(`${API}/v1/projects/${projectId}/artifacts`);
      if (!response.ok()) return `artifacts answered ${response.status()}`;
      const rows = (await response.json()).items as { asset_id: string; kind: string; digest: string; size_bytes: number }[];
      return rows
        .filter((row) => row.asset_id === assetId && row.kind === "openapi")
        .map((row) => `${row.digest}:${row.size_bytes}`)
        .join(",");
    })
    .toBe(`${DIGEST}:${BYTES.length}`);
});
