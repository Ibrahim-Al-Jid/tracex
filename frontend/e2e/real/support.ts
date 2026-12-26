import { expect, test as base, type APIRequestContext, type BrowserContext, type Page } from "@playwright/test";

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

export { expect };

/**
 * The CSRF token this session's writes have to carry.
 *
 * The API refuses an unsafe method that arrives without it, and rightly: the token is bound to the session and the web
 * client echoes it on every write. A spec's own setup writes therefore read it from the session endpoint, which is a
 * GET, rather than the check being relaxed to let a spec through.
 */
export async function csrfToken(page: Page): Promise<string> {
  const res = await page.request.get(`${API}/v1/session`);
  expect(res.ok(), await res.text()).toBeTruthy();
  return (await res.json()).csrf_token as string;
}

/**
 * One browser context for the whole file, signed in once. Every test in a file signs in as the same account, so a
 * context per test spent one login per test - about fifteen inside seventy seconds from one address - and the API's
 * login rule (a burst of ten, one token every six seconds) can refuse the last of them. The context keeps the session it
 * earned and each test gets a fresh page inside it, so nothing is copied out of a browser and replayed into another.
 *
 * `reset.real.spec.ts` and `session.real.spec.ts` keep Playwright's own `test` on purpose: the first asserts what a
 * signed-out visitor sees, and the second clears the session cookie to prove the screen sends them back to sign-in. Both
 * need a context that carries no session, which this one does by design.
 */
export const test = base.extend<{ context: BrowserContext; page: Page }, { sharedContext: BrowserContext }>({
  sharedContext: [
    async ({ browser }, use) => {
      const context = await browser.newContext();
      await use(context);
      await context.close();
    },
    { scope: "worker" },
  ],
  context: async ({ sharedContext }, use) => {
    await use(sharedContext);
  },
  page: async ({ sharedContext }, use) => {
    const page = await sharedContext.newPage();
    await use(page);
    await page.close();
  },
});

/** Which account the shared context currently holds, so the second test in a file does not sign in again. */
const signedIn = new WeakMap<BrowserContext, string>();

export async function signInAs(page: Page, email: string): Promise<void> {
  if (signedIn.get(page.context()) === email) {
    // The context already carries this account's session, so the test starts on the screen a signed-in visitor lands
    // on. That is the projects list, not "/": the landing page at "/" is public and never asks the API who is signed
    // in, so asserting the heading there failed for every test after the first in a file.
    await page.goto("/projects");
    try {
      await expect(page.getByRole("heading", { name: /^Welcome/ })).toBeVisible({ timeout: 15_000 });
      return;
    } catch {
      // A spec in this file can end the session on purpose - the expired-session journey signs out - so the context
      // no longer carries it. Fall through and sign in again rather than assert against a session that is gone.
      signedIn.delete(page.context());
    }
  }
  // First sign-in in this context, or a different account: start from a browser with no session, so the form is the
  // screen rather than the projects of whoever signed in before.
  await page.context().clearCookies();
  await page.goto("/login");
  await page.getByLabel("Username or email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: /^Welcome/ })).toBeVisible();
  signedIn.set(page.context(), email);
}

/**
 * Names a new project. The projects screen keeps the form closed beside a list and opens it on request, so this presses
 * the action first unless the form is already there, which it is on an account with no projects. Neither one is on
 * screen until the list has loaded, so this waits for whichever the screen settles on before deciding: a count read
 * first came back zero on an account whose action had not rendered yet.
 */
export async function openProjectForm(page: Page): Promise<void> {
  const name = page.getByLabel("Project name");
  const opener = page.getByRole("button", { name: "Add project" });
  await expect(name.or(opener).first()).toBeVisible();
  if (await name.count() === 0) {
    await opener.click();
  }
  await name.fill("");
}

/** The project id in an intake-source address, or null when the address is something else. */
export function intakeProjectId(address: string): string | null {
  const match = /\/projects\/([0-9a-f-]+)\/intake\/source$/.exec(address);
  return match?.[1] ?? null;
}

/** Whether the address is the intake page of a project other than the one the create started from. */
export function arrivedAtAnotherProject(address: string, startedOn: string | null): boolean {
  const id = intakeProjectId(address);
  return id !== null && id !== startedOn;
}

/** Creates a project through the screen and returns its id from the workspace URL. */
export async function createProject(page: Page, name: string): Promise<string> {
  const startedOn = intakeProjectId(page.url());
  await openProjectForm(page);
  await page.getByLabel("Project name").fill(name);
  await page.getByRole("button", { name: "Create project" }).click();
  if (startedOn === null) {
    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+\/intake\/source$/);
  } else {
    // Started from a project's own intake page, whose address already satisfies that pattern, and the create submits
    // asynchronously: the navigation can still be pending when this check evaluates, so the pattern alone can be
    // satisfied by the project the test was already on and its id can be returned as the new one. Wait for the
    // address to name a different project instead.
    await expect(page).toHaveURL((address) => arrivedAtAnotherProject(address.toString(), startedOn));
  }
  const match = /\/projects\/([0-9a-f-]+)\/intake\/source$/.exec(page.url());
  if (match === null || match[1] === undefined) throw new Error("no project id in the workspace URL");
  return match[1];
}
