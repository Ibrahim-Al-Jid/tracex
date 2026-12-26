import { chmodSync, statSync } from "node:fs";
import { expect, registerAccount, signInAs, test } from "./support";

/**
 * A real 5xx from the real API, reached through a real dependency failure, and what the person is shown.
 *
 * `frontend/e2e/errors.spec.ts` answers a 500 from a route handler, so it proves the client's handling of a body it was
 * handed and cannot prove what the stack does when something under it fails. This drives a genuine one: the local
 * secret store the job starts the API with (`TRACEX_SECRET_STORE_DIR`) is made unwritable for the length of one test, so
 * the API's own `secrets.put` raises, `save_key` maps it to `Unavailable`, and the browser receives a real 5xx carrying
 * the contract's `{code, message, request_id}`.
 *
 * Isolation, as the reason it is safe rather than as a promise: the directory is created by the job itself, lives
 * outside the repository, and is read by nothing but the API process that job started. The test process only changes a
 * mode bit on it and puts it back. No route is added, no production code changes, and no permission is widened.
 *
 * The one thing this cannot produce is a 500: `report_integrity` needs a stored report whose bytes no longer match its
 * digest, which needs a database client in this harness. That half stays open and is recorded as blocked rather than
 * quietly replaced by this.
 */
test("a real server error is shown to the reader, and the screen does not claim the connection was saved", async ({ page, request }) => {
  const store = process.env.TRACEX_SECRET_STORE_DIR;
  // Not a skip: this suite only runs where the job starts the stack, and a missing variable means the test would pass
  // while proving nothing. Failing names the reason instead.
  expect(store, "TRACEX_SECRET_STORE_DIR is not set, so there is no store to make fail").toBeTruthy();
  const storeDir = store as string;
  const before = statSync(storeDir).mode & 0o777;

  const email = await registerAccount(request, "server-error");
  await signInAs(page, email);
  await page.goto("/settings/models");
  await expect(page.getByRole("heading", { name: "Add a connection" })).toBeVisible();

  try {
    // The fault: the deployment's own store refuses the write. This is a real dependency failing, not a hook.
    chmodSync(storeDir, 0o500);

    await page.getByLabel("Provider").selectOption({ index: 1 });
    await page.getByLabel("API key").fill("a-key-that-will-never-be-stored");
    await page.getByRole("button", { name: "Add connection" }).click();

    // What the person sees: the server's own sentence and the reference beside it, in the alert the form renders.
    const alert = page.getByRole("alert");
    await expect(alert).toContainText("The model key could not be stored.");
    await expect(alert).toContainText(/ref [0-9a-zA-Z-]+/);

    // And what the screen must not claim: that the connection exists. The form is still the form, the key field is
    // still there to be corrected, and no connection row was added.
    await expect(page.getByRole("button", { name: "Add connection" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Model connections" })).toBeVisible();
    await expect(page.getByRole("button", { name: /Revoke/ })).toHaveCount(0);
  } finally {
    chmodSync(storeDir, before);
  }
});
