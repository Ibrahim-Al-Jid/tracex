import { fileURLToPath } from "node:url";
import { ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * The tools of a real review, against a real API and a real worker. The mock suite proves the screen's behaviour; what it
 * cannot prove is that the list the screen shows is the list the worker wrote, and - when the worker kept the bytes -
 * that the output the screen prints is the text the tool actually produced.
 *
 * Whether a run kept its output is the run's own answer (`raw_available`), and this journey reads that answer rather than
 * assuming it: a review whose tools kept nothing says so on every row, and the journey proves that sentence instead. It
 * fails if the list is empty, because a finished review always ran tools.
 */
test("lists the tools a real review ran, and opens the output when the run kept it", async ({ page, request }) => {
  const email = await registerAccount(request, "tool-output");
  await signInAs(page, email);
  await createProject(page, "e2e-tool-output");

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  await expect(page.getByText(/Upload stored/)).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Go to review" }).click();
  await page.getByRole("button", { name: "Start review" }).click();

  const tools = page.getByRole("region", { name: "Tools" });
  await expect(tools).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("link", { name: /Open results/ })).toBeVisible({ timeout: 180_000 });

  // A finished review lists what it ran. Waiting for the first row is waiting for the list itself; the section can hold
  // runs that kept their output beside runs that did not, so the two are counted rather than combined into one locator.
  const rows = tools.locator("li");
  await expect(rows.first()).toBeVisible({ timeout: 30_000 });
  const show = tools.getByRole("button", { name: "Show the output" });
  const none = tools.getByText("No raw output is kept for this run.");

  if (await show.count() > 0) {
    // At least one run kept its bytes, so the viewer is proved against real output.
    await show.first().click();
    const pre = tools.locator("pre");
    await expect(pre).toBeVisible();
    // The bytes are the tool's own text: not empty, and nothing in them became an element.
    await expect(pre).not.toBeEmpty();
    await expect(pre.locator("*")).toHaveCount(0);
    return;
  }
  // No run kept its output on this stack. That is a fact about the run, not a fault in the screen, and it is asserted as
  // the sentence the screen shows rather than passed over in silence.
  await expect(none.first()).toBeVisible();
  await expect(show).toHaveCount(0);
});
