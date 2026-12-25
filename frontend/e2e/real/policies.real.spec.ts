import { API, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * 3-F07: a policy version stored through the panel, proved by reading it back from the API.
 *
 * The policy's asset is created by the panel on the first store, so this journey asserts that too: it starts from a
 * project with no policy asset, stores a document through the interface, and then asks the API for the versions of the
 * asset the flow created. A screen-only assertion would pass against a client that never sent anything.
 */
const POLICY = '{"version": 1, "statements": [{"effect": "deny", "action": "delete", "resource": "billing/*"}]}';

test.beforeAll(async ({ request }) => {
  const health = await request.get(`${API}/v1/health`).catch(() => null);
  if (health === null || !health.ok()) {
    throw new Error(
      `no API stack at ${API} (${health === null ? "unreachable" : `health answered ${health.status()}`}): the ` +
      "web-e2e-real job starts PostgreSQL, the API and a worker, and this journey needs a server to store the version",
    );
  }
});

test("a policy version stored in the panel is a version the API lists", async ({ page, request }) => {
  const email = await registerAccount(request, "policies");
  await signInAs(page, email);
  const projectId = await createProject(page, "Policies project");

  await page.goto(`/projects/${projectId}/intake/source`);
  // The tab is clicked rather than deep-linked: the journey proves the navigation, not only the panel.
  await page.getByRole("link", { name: "Policies", exact: true }).click();
  await expect(page).toHaveURL(new RegExp("/intake/policies$"));
  await expect(page.getByRole("heading", { name: "Policies" })).toBeVisible();
  await expect(page.getByText("No versions yet")).toBeVisible();

  await page.getByLabel("Which policy this belongs to").fill("internal-policy");
  await page.getByLabel("What this version is called").fill("baseline");
  await page.getByLabel("The document").setInputFiles({
    name: "policy.json", mimeType: "application/octet-stream", buffer: Buffer.from(POLICY),
  });
  await page.getByRole("button", { name: "Store this version" }).click();

  // The flow created the policy's asset; find it the way the screen does, then read the versions the API holds.
  await expect
    .poll(async () => {
      const assets = await page.request.get(`${API}/v1/projects/${projectId}/assets`);
      if (!assets.ok()) return `assets answered ${assets.status()}`;
      const policy = (await assets.json()).items.find(
        (item: { kind: string; identifier: string }) => item.kind === "policy" && item.identifier === "internal-policy");
      if (policy === undefined) return "no policy asset yet";
      const versions = await page.request.get(`${API}/v1/projects/${projectId}/assets/${policy.id}/policies`);
      if (!versions.ok()) return `versions answered ${versions.status()}`;
      return ((await versions.json()).items as { label: string }[]).map((row) => row.label).join(",");
    })
    .toBe("baseline");

  // And the row the reader sees is that same version, which is the screen's half.
  await expect(page.getByText("baseline")).toBeVisible();
});
