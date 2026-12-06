import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const BASE = "http://127.0.0.1:4173";
export const API = "http://127.0.0.1:8000";
export const PASSWORD = "a long enough password";
export const ARCHIVE_PATH = new URL("../fixtures/express-app.zip", import.meta.url);

/** A new account for one spec file, so files do not share projects, connections or settings. */
export async function registerAccount(request: APIRequestContext, label: string): Promise<string> {
  const email = `e2e-${label}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.test`;
  const res = await request.post(`${API}/auth/register`, { headers: { Origin: BASE }, data: { email, password: PASSWORD } });
  expect(res.status(), await res.text()).toBe(201);
  return email;
}

export async function signInAs(page: Page, email: string): Promise<void> {
  await page.goto("/");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
}

/**
 * Names a new project. The projects screen keeps the form closed beside a list and opens it on request, so this presses
 * the action first unless the form is already there, which it is on an account with no projects. Neither one is on
 * screen until the list has loaded, so this waits for whichever the screen settles on before deciding: a count read
 * first came back zero on an account whose action had not rendered yet.
 */
export async function openProjectForm(page: Page): Promise<void> {
  const name = page.getByLabel("Project name");
  const opener = page.getByRole("button", { name: "Create a project" });
  await expect(name.or(opener).first()).toBeVisible();
  if (await name.count() === 0) {
    await opener.click();
  }
  await name.fill("");
}

/** Creates a project through the screen and returns its id from the workspace URL. */
export async function createProject(page: Page, name: string): Promise<string> {
  await openProjectForm(page);
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "New Project" }).click();
  await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+\/overview$/);
  const match = /\/projects\/([0-9a-f-]+)\/overview$/.exec(page.url());
  if (match === null || match[1] === undefined) throw new Error("no project id in the workspace URL");
  return match[1];
}
