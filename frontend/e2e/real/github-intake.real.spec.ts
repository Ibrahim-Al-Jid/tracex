import { createProject, expect, registerAccount, signInAs, test } from "./support";

// The CI stack exercises the callback setup error without GitHub credentials.
let email = "";
test.beforeAll(async ({ request }) => {
  email = await registerAccount(request, "intake");
});

test("reaches the intake screen from the workspace and reports that GitHub is not reachable", async ({ page }) => {
  await signInAs(page, email);
  await createProject(page, "e2e-intake");
  await page.getByRole("link", { name: "GitHub repositories" }).click();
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

test("starts the GitHub App flow and explains missing server configuration", async ({ page }) => {
  await signInAs(page, email);
  await page.getByRole("main").getByRole("link", { name: "e2e-intake" }).click();
  await page.getByRole("link", { name: "Input", exact: true }).click();
  await page.getByRole("link", { name: "GitHub repositories" }).click();
  await expect(page.getByLabel("Installation id")).toHaveCount(0);
  await page.getByRole("link", { name: "Connect GitHub" }).click();
  await expect(page).toHaveURL(/github_error=github_not_configured/);
  await expect(page.getByRole("alert")).toContainText("GitHub App credentials are missing");
  await expect(page.getByRole("button", { name: "Import repository" })).toBeDisabled();
});
