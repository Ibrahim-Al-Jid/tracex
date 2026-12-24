import { expect, test, type Page } from "@playwright/test";
import { json } from "./support";

/**
 * E1.2: one openapi asset's contract screen, in the browser. The API is answered by interception like every other spec
 * here, so the flow runs without the backend stack: what this covers is the three states the plan asks a screen for -
 * empty, loading and rejected - plus the stored answer, and the way in from the asset row that already shows the asset.
 */

const project = { id: "p1", name: "Billing API", state: "active", created_at: "2026-12-01T09:14:00Z" };
const openapiAsset = { id: "a1", identifier: "billing.openapi.json", kind: "openapi", exposure: "internal", criticality: "high" };
const sourceAsset = { id: "a2", identifier: "src.zip", kind: "source", exposure: "unknown", criticality: "unknown" };
const stored = {
  id: "ver-9f3c",
  artifact_id: "art-2b71",
  label: "v1",
  digest: "3a7bd3e2360a3d29eea436fcfb7e44c735d117c42d1c1825420b6b9942dd4f1b",
  size_bytes: 4128,
  created_at: "2026-12-24T20:14:00Z",
};
const documentBody = JSON.stringify({ openapi: "3.0.3", info: { title: "Billing", version: "1.0.0" }, paths: {} });

async function signedIn(page: Page, assets = [openapiAsset]) {
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/account", (r) => r.fulfill(json(200, {
    id: "acc-1", username: "malak", name: "Malak", email: "malak@example.test",
    created_at: "2026-12-01T09:14:00Z", avatar_url: null, default_model: null,
    zip_max_compressed_bytes: 50 * 1024 * 1024,
  })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/projects/p1/scans", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/projects/p1/assets", (r) => r.fulfill(json(200, { items: assets, next_cursor: null })));
}

async function chooseAndSend(page: Page, label = "v1") {
  await page.setInputFiles("#contract-document", {
    name: "billing.openapi.json", mimeType: "application/json", buffer: Buffer.from(documentBody),
  });
  await page.getByLabel("Label").fill(label);
  await page.getByRole("button", { name: "Store contract" }).click();
}

test("says this asset has no contract yet, then shows the digest and the size that came back", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/projects/p1/assets/a1/contracts**", (r) => r.fulfill(json(201, stored)));

  await page.goto("/projects/p1/assets/a1/contract");

  await expect(page.getByRole("heading", { name: "API contract", level: 1 })).toBeVisible();
  await expect(page.getByText("No contract stored yet")).toBeVisible();
  await expect(page.getByText("billing.openapi.json")).toBeVisible();

  await chooseAndSend(page);

  await expect(page.getByText("Stored contract")).toBeVisible();
  await expect(page.getByText(stored.digest)).toBeVisible();
  await expect(page.getByText("4.0 KB (4,128 bytes)")).toBeVisible();
  await expect(page.getByText("No contract stored yet")).toHaveCount(0);
});

test("shows the document on its way while the request is in flight", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/projects/p1/assets/a1/contracts**", async (r) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await r.fulfill(json(201, stored));
  });

  await page.goto("/projects/p1/assets/a1/contract");
  await chooseAndSend(page);

  await expect(page.getByText("Storing the contract…")).toBeVisible();
  await expect(page.getByRole("button", { name: "Storing…" })).toBeDisabled();
  await expect(page.getByText("Stored contract")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Storing the contract…")).toHaveCount(0);
});

test("shows the server's own refusal, named once, instead of a generic line", async ({ page }) => {
  await signedIn(page);
  await page.route("**/v1/projects/p1/assets/a1/contracts**", (r) => r.fulfill(json(413, {
    code: "too_large", message: "The document is larger than this server accepts.", retryable: false, request_id: "req-7c1a",
  })));

  await page.goto("/projects/p1/assets/a1/contract");
  await chooseAndSend(page);

  const banner = page.getByRole("alert");
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("Document too large");
  await expect(banner).toContainText("The document is larger than this server accepts. (ref req-7c1a)");
  // The label names the kind and the server's sentence says it once: two statements of the same thing was the stutter.
  await expect(banner.getByText("The document is larger than this server accepts.")).toHaveCount(1);
  await expect(page.getByText("Stored contract")).toHaveCount(0);
});

test("is reachable from the asset row that already shows the openapi asset", async ({ page }) => {
  // The settings screen lists assets of every kind, so it is where a user already meets an openapi asset; the row
  // carries the way into its contract. A source asset's row does not, because that asset cannot hold a contract.
  await signedIn(page, [openapiAsset, sourceAsset]);
  await page.goto("/projects/p1/settings");

  await expect(page.getByText("billing.openapi.json")).toBeVisible();
  await expect(page.getByRole("link", { name: "OpenAPI contract" })).toHaveCount(1);

  await page.getByRole("link", { name: "OpenAPI contract" }).click();

  await expect(page).toHaveURL(/\/projects\/p1\/assets\/a1\/contract$/);
  await expect(page.getByRole("heading", { name: "API contract", level: 1 })).toBeVisible();
  await expect(page.getByText("No contract stored yet")).toBeVisible();
});
