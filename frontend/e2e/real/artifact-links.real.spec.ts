import { API, BASE, createProject, csrfToken, expect, registerAccount, signInAs, test } from "./support";

/**
 * 3-F08: a link recorded through the interface, proved by reading it back from the API.
 *
 * The read-back is the point. A journey that asserted the row appeared on screen would pass against a client that never
 * sent anything; asking the API what it stored is the only evidence that the browser action persisted. The two artifact
 * versions are created through the API because they are the input to the screen, not the thing under test - the link is
 * written by the panel, and the assertion is what the server holds afterwards.
 *
 * The account is registered for this file alone, and the digests come from the contract uploads' own answers rather
 * than from anything computed here.
 */
const CONTRACT = JSON.stringify({ openapi: "3.1.0", info: { title: "acme", version: "1" }, paths: {} });

test.beforeAll(async ({ request }) => {
  const health = await request.get(`${API}/v1/health`).catch(() => null);
  if (health === null || !health.ok()) {
    throw new Error(
      `no API stack at ${API} (${health === null ? "unreachable" : `health answered ${health.status()}`}): the ` +
      "web-e2e-real job starts PostgreSQL, the API and a worker, and this journey needs a server to store the link",
    );
  }
});

test("a link recorded in the panel is a row the API can read back", async ({ page, request }) => {
  const email = await registerAccount(request, "artifact-links");
  await signInAs(page, email);
  const projectId = await createProject(page, "Links project");

  const token = await csrfToken(page);
  // The two versions, made the way a reader makes them: an asset, then a contract stored against it.
  const version = async (identifier: string, key: string) => {
    // The API refuses a mutating request that arrives without the app's origin and the session's CSRF token, so the
    // setup calls carry both.
    const asset = await page.request.post(`${API}/v1/projects/${projectId}/assets`,
      { data: { identifier, kind: "url" }, headers: { Origin: BASE, "X-CSRF-Token": token } });
    expect(asset.ok(), await asset.text()).toBeTruthy();
    const assetId = (await asset.json()).id as string;
    const stored = await page.request.post(`${API}/v1/projects/${projectId}/assets/${assetId}/contracts?label=${key}`, {
      data: CONTRACT,
      headers: { Origin: BASE, "X-CSRF-Token": token, "Idempotency-Key": `links-${key}`,
                 "Content-Type": "application/json" },
    });
    expect(stored.ok(), await stored.text()).toBeTruthy();
    const body = await stored.json();
    return { id: body.id as string, digest: body.digest as string };
  };
  const left = await version("https://left.example/openapi.json", "left");
  const right = await version("https://right.example/openapi.json", "right");

  await page.goto(`/projects/${projectId}/intake/source`);
  // The tab is clicked rather than deep-linked: the journey proves the navigation, not only the panel.
  await page.getByTestId("intake-tab-links").click();
  await expect(page).toHaveURL(new RegExp("/intake/links$"));
  await expect(page.getByRole("heading", { name: "Artifact links" })).toBeVisible();

  await page.getByLabel("The version that does the referring").fill(left.id);
  await page.getByLabel("The referring version's SHA-256, as you believe it to be").fill(left.digest);
  await page.getByLabel("The version it refers to").fill(right.id);
  await page.getByLabel("The referred version's SHA-256, as you believe it to be").fill(right.digest);
  await page.getByRole("button", { name: "Record the link" }).click();

  // What the server holds, read by the API rather than from the screen.
  await expect
    .poll(async () => {
      const answer = await page.request.get(`${API}/v1/projects/${projectId}/artifact-links`);
      if (!answer.ok()) return `list answered ${answer.status()}`;
      const items = (await answer.json()).items as { left_artifact_version_id: string; right_artifact_version_id: string; state: string }[];
      return items.map((item) => `${item.left_artifact_version_id}->${item.right_artifact_version_id}:${item.state}`).join(",");
    })
    .toBe(`${left.id}->${right.id}:verified`);

  // And the row the reader sees is that same statement, which is the screen doing its half.
  await expect(page.getByText(left.id)).toBeVisible();
  await expect(page.getByText(right.id)).toBeVisible();
  await expect(page.getByText("verified", { exact: true })).toBeVisible();
});
