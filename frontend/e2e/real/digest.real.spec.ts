import { fileURLToPath } from "node:url";
import { API, ARCHIVE_PATH, createProject, expect, registerAccount, signInAs, test } from "./support";

/**
 * The upload digest, judged by the server rather than by a mock.
 *
 * The client hashes the archive before it asks for an upload intent, and the API compares the digest it computes over
 * the bytes it received with the digest the intent declared. So the server's answer is the only evidence that matters:
 * a client digest that does not match the server's is refused, and no amount of agreement between two client-side
 * implementations can stand in for that.
 *
 * Two runs on one synthetic fixture: the honest one, which the server must accept, and one with a deliberately wrong
 * declared digest, which the server must refuse. The fixture is the repository's own test archive
 * (`e2e/fixtures/express-app.zip`), not user data, and the account is registered for this file alone.
 */
const INTENT = (projectId: string) => `/v1/projects/${projectId}/upload-intents`;

/** A 64-character hex digest that is deliberately not the archive's, for the negative control. */
const WRONG_DIGEST = "0".repeat(64);

test.beforeAll(async ({ request }) => {
  // A failure, not a skip. Without the stack there is no server to judge the digest, and a test that goes green because
  // it never reached one is worse than no test at all - so the absence of the stack is itself the failure, named.
  const health = await request.get(`${API}/v1/health`).catch(() => null);
  if (health === null || !health.ok()) {
    throw new Error(
      `no API stack at ${API} (${health === null ? "unreachable" : `health answered ${health.status()}`}): the ` +
      "web-e2e-real job starts PostgreSQL, the API and a worker, and this test needs a server to judge the digest",
    );
  }
});

test("the server accepts the digest the client declares, and refuses a wrong one", async ({ page, request }) => {
  const email = await registerAccount(request, "digest");
  await signInAs(page, email);
  const projectId = await createProject(page, "e2e-digest");

  // What the client declares, read from the request rather than assumed.
  let declared: string | null = null;
  page.on("request", (sent) => {
    if (sent.method() === "POST" && new URL(sent.url()).pathname === INTENT(projectId)) {
      const body = sent.postDataJSON() as { expected_digest?: string } | null;
      declared = body?.expected_digest ?? null;
    }
  });

  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  const [content, finalized] = await Promise.all([
    page.waitForResponse(
      (response) => response.request().method() === "PUT"
        && /\/upload-intents\/[^/]+\/content$/.test(new URL(response.url()).pathname),
      { timeout: 0 },
    ),
    page.waitForResponse(
      (response) => response.request().method() === "POST"
        && new URL(response.url()).pathname === `/v1/projects/${projectId}/artifacts/finalize`,
      { timeout: 0 },
    ),
    page.getByRole("button", { name: "Upload archive" }).click(),
  ]);

  expect(declared, "the client declared a digest with the intent").toMatch(/^[0-9a-f]{64}$/);
  // The server hashed the bytes it received and compared them with the declared digest. This is the acceptance.
  expect(content.ok(), `the server refused the honest upload: ${content.status()}`).toBe(true);
  expect(finalized.ok(), `the server refused the finalize: ${finalized.status()}`).toBe(true);
  await expect(page.getByText(/Upload stored/)).toBeVisible();

  // The negative control, on the same fixture: a wrong declared digest must be refused by the server, not by the screen.
  const second = await createProject(page, "e2e-digest-wrong");
  await page.route(
    (url) => url.pathname === INTENT(second),
    async (route) => {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      await route.continue({ postData: JSON.stringify({ ...body, expected_digest: WRONG_DIGEST }) });
    },
  );

  const refused = page.waitForResponse(
    (response) => response.request().method() === "PUT"
      && /\/upload-intents\/[^/]+\/content$/.test(new URL(response.url()).pathname),
    { timeout: 0 },
  );
  await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
  await page.getByRole("button", { name: "Upload archive" }).click();
  const answer = await refused;
  // Where the comparison really happens: `modules/ingestion/service.py:191-193` compares the body's size and digest with
  // the intent's declared ones and raises `Unprocessable` - so the refusal arrives on the content upload as a 422, not
  // at finalize. (Finalize has a second gate of its own, `store.get_verified` with a `digest_mismatch` reject, which
  // this case never reaches.) Pinning the status is the point: a looser "not ok" would pass on a server that refused
  // for the wrong reason.
  expect(answer.ok(), `the server accepted a wrong digest: ${answer.status()}`).toBe(false);
  expect(answer.status(), "the content upload is where the declared digest is compared").toBe(422);
  expect(((await answer.json()) as { code?: string }).code).toBe("unprocessable");
  await expect(page.getByText(/Upload stored/)).toHaveCount(0);
});
