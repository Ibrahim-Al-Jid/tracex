import { expect, test } from "@playwright/test";
import { createProject, registerAccount, signInAs } from "./support";

/**
 * The GitHub intake screen against the real API (B7). The CI stack has no GitHub App configured and no network
 * route to GitHub, so these journeys prove what the screen does with the answers the real API gives in that state:
 * an empty installation list, a refused id, and the retryable "GitHub could not be reached" answer. They do not
 * import a repository from GitHub; no journey in this suite does.
 */
let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "intake");
});

test("reaches the intake screen from the workspace and shows the empty state", async ({ page }) => {
  await signInAs(page, email);
  await createProject(page, "e2e-intake");
  await page.getByRole("link", { name: "Import from GitHub" }).click();
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+\/intake$/);
  await expect(page.getByRole("heading", { name: "Import from GitHub" })).toBeVisible();
  await expect(page.getByText(/No installation yet/)).toBeVisible();
  await expect(page.getByText("Register an active installation above to choose a repository.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Import repository" })).toBeDisabled();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Import from GitHub" })).toBeVisible();
});

test("refuses a bad installation id and shows the real answer when GitHub is not reachable", async ({ page }) => {
  await signInAs(page, email);
  await page.getByRole("main").getByRole("link", { name: "e2e-intake" }).click();
  await page.getByRole("link", { name: "Import from GitHub" }).click();

  await page.getByLabel("Installation id").fill("not-a-number");
  await page.getByRole("button", { name: "Register installation" }).click();
  await expect(page.getByText("Use the numeric installation id GitHub shows for the App.")).toBeVisible();

  await page.getByLabel("Installation id").fill("188919860");
  await page.getByRole("button", { name: "Register installation" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "GitHub could not be reached." })).toBeVisible();
  await expect(page.getByText(/No installation yet/)).toBeVisible();
});
