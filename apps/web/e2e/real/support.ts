import { expect, type APIRequestContext, type BrowserContext, type Page } from "@playwright/test";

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

type StoredSession = Awaited<ReturnType<BrowserContext["storageState"]>>;

/**
 * What a signed-in account already earned. Every test in a file signs in as the same account, so without this the suite
 * spends one login per test - about fifteen inside seventy seconds from one address - and the API's login rule allows a
 * burst of ten with one token every six seconds, which a run can exhaust. A file now signs in once; a spec that signs in
 * as a different account gets its own first sign-in because the map is keyed by the address it signs in as.
 */
const sessions = new Map<string, StoredSession>();

export async function signInAs(page: Page, email: string): Promise<void> {
  const saved = sessions.get(email);
  if (saved !== undefined) {
    // The session is a cookie, so loading what the first sign-in earned is the whole of it. The heading below is what
    // proves the API accepted it: a state that stopped working fails here rather than passing quietly.
    await page.context().addCookies(saved.cookies);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
    return;
  }
  await page.goto("/");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  sessions.set(email, await page.context().storageState());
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
