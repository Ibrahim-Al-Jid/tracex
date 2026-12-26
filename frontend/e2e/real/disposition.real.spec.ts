import { fileURLToPath } from "node:url";
import { API, ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * The owner's decision on a finding, written to the real API.
 *
 * `frontend/e2e/dispositions.spec.ts` answers the disposition write from a route handler, so it can prove what the
 * screen does with the answer it is given and cannot prove that a decision reaches the database. This spec makes the
 * write for real: a real account, a real review over the archive, the first finding it produced, one decision saved
 * through the screen, and then two reads of the same decision that the page did not produce — the API's own answer and
 * a reloaded page. The response status is asserted too, because a client that renders a decision it never stored looks
 * exactly like one that stored it until something reads the server.
 */
test("records a decision on a real finding, and the API answers with it afterwards", async ({ page, request }) => {
  const email = await registerAccount(request, "disposition");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-disposition");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();
  await page.getByRole("button", { name: "Start review" }).click();

  const openResults = page.getByRole("link", { name: /Open results/ });
  await expect(openResults).toBeVisible({ timeout: 180_000 });
  await openResults.click();
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();

  const table = page.getByRole("table", { name: "Findings" });
  const firstRow = table.locator("tbody tr").first();
  await expect(firstRow).toBeVisible({ timeout: 30_000 });
  await firstRow.click();
  await page.getByRole("complementary", { name: "Finding detail" }).getByRole("link").first().click();
  await expect(page).toHaveURL(new RegExp(`/projects/${projectId}/findings/[^/?]+\\?review=`));

  // The finding this page is about, and the review it was raised in, both read from the address the screen is on.
  const address = new URL(page.url());
  const findingId = address.pathname.split("/").pop() ?? "";
  const scanId = address.searchParams.get("review") ?? "";
  expect(findingId).not.toBe("");
  expect(scanId).not.toBe("");

  const panel = page.getByRole("region", { name: "Decision" });
  await expect(panel.getByTestId("decision-state")).toHaveText("Open");

  const reason = "the framework sets this header, not our code";
  await panel.getByLabel("Set the decision to").selectOption("false_positive");
  await panel.getByLabel("Why this decision").fill(reason);
  // The write itself: the status is the server's, not a route handler's, so a 200 here is a row that was stored.
  const [saved] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/findings/${findingId}/disposition`) && r.request().method() === "PUT"),
    panel.getByRole("button", { name: "Save decision" }).click(),
  ]);
  expect(saved.status(), await saved.text()).toBe(200);

  await expect(panel.getByTestId("decision-state")).toHaveText("False positive");
  await expect(panel.getByTestId("decision-cause")).toHaveText("Set by the owner of this project.");
  await expect(panel.getByText(reason)).toBeVisible();

  // Read back through the API, not through the page: this is the row the write left behind.
  const readBack = await request.get(`${API}/v1/projects/${projectId}/scans/${scanId}/findings/${findingId}`);
  expect(readBack.status(), await readBack.text()).toBe(200);
  const stored = (await readBack.json()) as { disposition: { state: string; reason: string; cause: string } | null };
  expect(stored.disposition?.state).toBe("false_positive");
  expect(stored.disposition?.reason).toBe(reason);

  // And a page that kept nothing in memory still shows it, because the decision is the server's answer.
  await page.reload();
  const reloaded = page.getByRole("region", { name: "Decision" });
  await expect(reloaded.getByTestId("decision-state")).toHaveText("False positive");
  await expect(reloaded.getByText(reason)).toBeVisible();
});
