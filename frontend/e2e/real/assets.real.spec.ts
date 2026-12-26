import { API, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * 3-F05: an asset created from the Input panel, with the kind chosen there, proved by reading it back from the API.
 *
 * The unit test beside the panel proves the selector offers three kinds. It cannot prove the interface creates one, so
 * this journey picks a kind in the panel, creates the asset, and then asks the API what it holds - a screen-only
 * assertion would pass against a client that never sent anything.
 *
 * The second journey in this file is the chain into 3-F01: choosing the contract kind has to leave the reader at the
 * address the document is stored at, or the contract screen has no way in that a user can take.
 */
const ADDRESS = "https://service.example/api";

test.beforeAll(async ({ request }) => {
  const health = await request.get(`${API}/v1/health`).catch(() => null);
  if (health === null || !health.ok()) {
    throw new Error(
      `no API stack at ${API} (${health === null ? "unreachable" : `health answered ${health.status()}`}): the ` +
      "web-e2e-real job starts PostgreSQL, the API and a worker, and this journey needs a server to create the asset",
    );
  }
});

test("an address created in the panel is an asset of kind url the API lists", async ({ page, request }) => {
  const email = await registerAccount(request, "assets");
  await signInAs(page, email);
  const projectId = await createProject(page, "Assets project");

  await page.goto(`/projects/${projectId}/intake/source`);
  await expect(page.getByRole("heading", { name: "Add an asset" })).toBeVisible();
  await expect(page.getByText("No assets yet")).toBeVisible();

  await page.getByLabel("What it is called").fill(ADDRESS);
  await page.getByLabel("What kind of thing it is").selectOption("url");
  await page.getByRole("button", { name: "Create the asset" }).click();

  // The panel says what it made; the API is then asked separately, which is the half that proves the request happened.
  await expect(page.getByText(`${ADDRESS} is now an asset of kind url.`)).toBeVisible();
  const listed = await page.request.get(`${API}/v1/projects/${projectId}/assets`);
  expect(listed.ok()).toBe(true);
  const items = (await listed.json()).items as { id: string; identifier: string; kind: string }[];
  expect(items.filter((item) => item.identifier === ADDRESS && item.kind === "url")).toHaveLength(1);
});

test("choosing the contract kind leaves the reader at the address its document is stored at", async ({ page, request }) => {
  const email = await registerAccount(request, "assets-contract");
  await signInAs(page, email);
  const projectId = await createProject(page, "Contract asset project");

  await page.goto(`/projects/${projectId}/intake/source`);
  await page.getByLabel("What it is called").fill("pets-openapi.json");
  await page.getByLabel("What kind of thing it is").selectOption("openapi");
  await page.getByRole("button", { name: "Create the asset" }).click();

  const onward = page.getByRole("link", { name: "Store its contract document" });
  await expect(onward).toBeVisible();
  const href = await onward.getAttribute("href");
  expect(href).toMatch(new RegExp(`^/projects/${projectId}/assets/[0-9a-fA-F-]{36}/contract$`));

  await onward.click();
  await expect(page).toHaveURL(/\/assets\/[0-9a-fA-F-]{36}\/contract$/);
  await expect(page.getByRole("heading", { name: "OpenAPI contract" })).toBeVisible();

  // The id in the address is the asset the panel just created, of the kind it was created with: read from the API, not
  // from the link the panel printed.
  const assetId = new URL(page.url()).pathname.split("/").at(-2);
  const listed = await page.request.get(`${API}/v1/projects/${projectId}/assets`);
  expect(listed.ok()).toBe(true);
  const items = (await listed.json()).items as { id: string; identifier: string; kind: string }[];
  expect(items.some((item) => item.id === assetId && item.kind === "openapi"
    && item.identifier === "pets-openapi.json")).toBe(true);
});
