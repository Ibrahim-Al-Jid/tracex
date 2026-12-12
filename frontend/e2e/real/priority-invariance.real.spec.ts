import { inflateSync } from "node:zlib";
import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, BASE, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * An override is a decision about later reviews. It must not edit what a stored review recorded, and the PDF the API
 * renders from that stored body must keep the priority the review gave the finding.
 *
 * Two things are proved here, and they are different claims:
 *   - the stored finding and the page still carry the review's own priority after the override;
 *   - the PDF rendered from that body still names it - and is byte-identical before and after the override, which is
 *     determinism of the render from the stored body, not a second proof of the priority.
 */
test("an override leaves the review's own priority, its stored finding and its PDF alone", async ({ page, request }) => {
  const email = await registerAccount(request, "priority-invariance");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-priority");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();
  await page.getByRole("button", { name: "Start review" }).click();

  // The results are the review: the scan id comes from the address the link goes to, so the API reads below are about
  // the same review the screen is showing.
  const openResults = page.getByRole("link", { name: /Open results/ });
  await expect(openResults).toBeVisible({ timeout: 180_000 });
  await openResults.click();
  await expect(page.getByRole("heading", { name: "Review results" })).toBeVisible();
  const scanId = new URL(page.url()).pathname.split("/").at(-1);
  expect(scanId, "the results address names the review").toBeTruthy();
  if (scanId === undefined) throw new Error("no review id in the address");

  // The finding is opened the way a reader opens it: the first row of the review's table, then the pane's own link. The
  // finding id comes from the address that link goes to, so the reads below are about this finding and not about
  // whatever order the API happens to list them in.
  const table = page.getByRole("table", { name: "Findings" });
  const firstRow = table.locator("tbody tr").first();
  await expect(firstRow).toBeVisible({ timeout: 30_000 });
  await firstRow.click();
  const detail = page.getByRole("complementary", { name: "Finding detail" });
  const toFinding = detail.getByRole("link").first();
  const href = await toFinding.getAttribute("href");
  const findingId = href?.match(/\/findings\/([^/?]+)/)?.[1];
  expect(findingId, "the pane links to a finding").toBeTruthy();
  if (findingId === undefined) throw new Error("no finding id in the pane's link");
  await toFinding.click();
  await expect(page).toHaveURL(new RegExp(`/projects/${projectId}/findings/${findingId}\\?review=`));

  // The exact finding this screen is showing, read through the signed-in page's own context.
  const readFinding = async () => {
    const response = await page.request.get(new URL(`/v1/projects/${projectId}/scans/${scanId}/findings/${findingId}`, BASE).href);
    expect(response.status()).toBe(200);
    return (await response.json()) as { finding_id: string; weakness_id: string; priority: string };
  };
  const stored = await readFinding();
  const recorded = stored.priority;
  await expect(page.getByRole("region", { name: "Priority" })).toContainText(`This review recorded ${recorded}.`);

  const pdfText = async () => {
    const response = await page.request.get(new URL(`/v1/projects/${projectId}/scans/${scanId}/report.pdf`, BASE).href);
    expect(response.status()).toBe(200);
    const body = await response.body();
    return { body, text: textOf(body) };
  };

  const before = await pdfText();
  expect(before.body.subarray(0, 4).toString()).toBe("%PDF");
  // The PDF is rendered from the stored body, so this finding's check and the priority the review recorded are in it.
  expect(before.text, "the PDF names the check this finding came from").toContain(stored.weakness_id);
  expect(before.text, "the PDF names the priority the review recorded").toContain(recorded);

  const chosen = recorded === "P0" ? "P3" : "P0";
  await page.getByLabel("Set the priority to").selectOption(chosen);
  await page.getByLabel("Why this priority").fill("the owner disagrees with this band for this project");
  await page.getByRole("button", { name: "Save priority" }).click();
  await expect(page.getByTestId("your-priority")).toContainText(`Your priority: ${chosen}, from the next review`);

  // The review's own priority is still what the screen says, and the stored finding still carries it.
  await expect(page.getByRole("region", { name: "Priority" })).toContainText(`This review recorded ${recorded}.`);
  const unchanged = await readFinding();
  expect(unchanged.priority).toBe(recorded);

  const later = await pdfText();
  expect(later.text).toContain(recorded);
  // Determinism, said as determinism: the render is a pure function of the stored body, which the override did not touch.
  expect(later.body.equals(before.body), "the PDF is the same bytes after an override").toBe(true);
});

/**
 * The text of a PDF, read by inflating its streams. Enough for a journey that asks whether a word the review recorded is
 * in the document: the generator writes text as literal strings inside a Flate-compressed content stream.
 */
function textOf(pdf: Buffer): string {
  const marker = Buffer.from("stream");
  const end = Buffer.from("endstream");
  const parts: string[] = [];
  let at = pdf.indexOf(marker);
  while (at !== -1) {
    const start = at + marker.length + 1;
    const stop = pdf.indexOf(end, start);
    if (stop === -1) break;
    const raw = pdf.subarray(start, stop);
    try {
      parts.push(inflateSync(raw).toString("latin1"));
    } catch {
      // This renderer writes plain literal streams as well as compressed ones, so an inflated stream is not the only place
      // text lives. The bytes between the markers are the content stream itself in that case.
      parts.push(raw.toString("latin1"));
    }
    at = pdf.indexOf(marker, stop);
  }
  return parts.join("\n");
}
