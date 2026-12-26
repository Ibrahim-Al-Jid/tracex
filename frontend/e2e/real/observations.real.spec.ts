import { API, BASE, createProject, csrfToken, expect, registerAccount, signInAs, test } from "./support";

/**
 * 3-F06: an observation entered in the panel, proved by reading it back from the API.
 *
 * The read-back is the assertion. A journey that only checked the row appeared on screen would pass against a client
 * that never sent anything, so after the browser action this asks the API what it stored and compares the source, the
 * capture instant and the record count. The asset is created through the API because it is the screen's input; the
 * observation is the thing under test.
 */
test.beforeAll(async ({ request }) => {
  const health = await request.get(`${API}/v1/health`).catch(() => null);
  if (health === null || !health.ok()) {
    throw new Error(
      `no API stack at ${API} (${health === null ? "unreachable" : `health answered ${health.status()}`}): the ` +
      "web-e2e-real job starts PostgreSQL, the API and a worker, and this journey needs a server to store the record",
    );
  }
});

test("a record entered in the panel is a row the API can read back", async ({ page, request }) => {
  const email = await registerAccount(request, "observations");
  await signInAs(page, email);
  const projectId = await createProject(page, "Observations project");
  // The API refuses a mutating request that arrives without the app's origin and the session's CSRF token, so the
  // setup call carries both.
  const token = await csrfToken(page);
  const asset = await page.request.post(`${API}/v1/projects/${projectId}/assets`,
    { data: { identifier: "observations-app", kind: "source" },
      headers: { Origin: BASE, "X-CSRF-Token": token } });
  expect(asset.ok(), await asset.text()).toBeTruthy();
  const assetId = (await asset.json()).id as string;

  await page.goto(`/projects/${projectId}/intake/source`);
  // The tab is clicked rather than deep-linked: the journey proves the navigation, not only the panel.
  await page.getByTestId("intake-tab-observations").click();
  await expect(page).toHaveURL(new RegExp("/intake/observations$"));
  await expect(page.getByRole("heading", { name: "Observations" })).toBeVisible();
  await page.getByLabel("The asset these observations are about").selectOption(assetId);
  await page.getByLabel("Where it came from").fill("acme-inventory");
  await page.getByLabel("When the source captured it").fill("2026-12-20T09:00");
  await page.getByLabel("The record itself, as JSON").fill('{"hosts": ["a", "b"]}');
  await page.getByRole("button", { name: "Record it" }).click();

  await expect
    .poll(async () => {
      const answer = await page.request.get(`${API}/v1/projects/${projectId}/assets/${assetId}/observations`);
      if (!answer.ok()) return `list answered ${answer.status()}`;
      const items = (await answer.json()).items as { source: string; record_count: number }[];
      return items.map((item) => `${item.source}:${item.record_count}`).join(",");
    })
    .toBe("acme-inventory:1");

  // The capture instant the server stored is the one the form meant, read back rather than assumed from the screen.
  const stored = await page.request.get(`${API}/v1/projects/${projectId}/assets/${assetId}/observations`);
  const row = (await stored.json()).items[0] as { captured_at: string };
  expect(new Date(row.captured_at).toISOString()).toBe("2026-12-20T09:00:00.000Z");

  await expect(page.getByText("acme-inventory")).toBeVisible();
  await expect(page.getByText(/captured 20 Dec 2026/)).toBeVisible();
});
