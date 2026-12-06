import { expect, test } from "@playwright/test";
import { createProject, registerAccount, signInAs } from "./support";

/**
 * The GitHub intake screen against the real API (B7). The CI stack has no GitHub App configured and no network route
 * to GitHub, so both the account list and the registration answer 503 "GitHub could not be reached." These journeys
 * prove what the screen does with those real answers: it reports them instead of waiting, it keeps the numeric
 * installation id behind connection troubleshooting, and it refuses an id that is not a number before any request.
 * They do not import a repository from GitHub; no journey in this suite does.
 */
let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "intake");
});

test("reaches the intake screen from the workspace and reports that GitHub is not reachable", async ({ page }) => {
  await signInAs(page, email);
  await createProject(page, "e2e-intake");
  await page.getByRole("link", { name: "Import from GitHub" }).click();
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+\/intake$/);
  await expect(page.getByRole("heading", { name: "Import from GitHub" })).toBeVisible();

  // The account list is the first thing this screen reads, and the real answer here is a refusal, not an empty list.
  await expect(page.getByRole("alert").filter({ hasText: "GitHub could not be reached." }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Import repository" })).toBeDisabled();
  // A picker with nothing to ask about says so rather than claiming to load repositories.
  // The section around the picker is named "Repository and commit", so the label has to be exact to reach the
  // select alone rather than both.
  await expect(page.getByLabel("Repository", { exact: true })).toContainText("Connect a GitHub account first");

  await page.reload();
  await expect(page.getByRole("heading", { name: "Import from GitHub" })).toBeVisible();
});

test("refuses a bad installation id, and reports the real answer when GitHub is not reachable", async ({ page }) => {
  await signInAs(page, email);
  await page.getByRole("main").getByRole("link", { name: "e2e-intake" }).click();
  await page.getByRole("link", { name: "Import from GitHub" }).click();

  // The id form lives behind connection troubleshooting now, so it is opened rather than sitting in the normal path.
  await page.getByText("Connection troubleshooting: register an installation id").click();
  await page.getByLabel("Installation id").fill("not-a-number");
  await page.getByRole("button", { name: "Register installation" }).click();
  await expect(page.getByText("Use the numeric installation id GitHub shows for the App.")).toBeVisible();

  await page.getByLabel("Installation id").fill("188919860");
  await page.getByRole("button", { name: "Register installation" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "GitHub could not be reached." }).first()).toBeVisible();
  // Nothing was connected, so the import is still unavailable.
  await expect(page.getByRole("button", { name: "Import repository" })).toBeDisabled();
});
