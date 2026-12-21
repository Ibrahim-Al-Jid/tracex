import { fileURLToPath } from "node:url";
import type { Response } from "@playwright/test";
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
  // The breadcrumb renders only in the loaded branch (`:33-37`), so waiting for the breadcrumb's own link is what
  // establishes that the intake page for this project has loaded. It has to be that link, not any link with the same
  // name: the rail renders every recent project as a link of the same accessible name (`Sidebar.tsx:117-122`, fed by
  // `useProjects()`), so an unscoped lookup can be satisfied by the rail and passing it would not establish that.
  const breadcrumb = page.getByRole("navigation", { name: "Breadcrumb" });
  await expect(breadcrumb.getByRole("link", { name: "e2e-digest-wrong" })).toBeVisible();
  // The intent is where the wrong digest can be declared: the content upload carries the archive bytes themselves,
  // so the digest the server compares is its own hash of what it received (`modules/ingestion/service.py:192`). The
  // app hashes the real file honestly; we lie only about what the intent expects.
  await page.route(
    (url) => url.pathname === INTENT(second),
    async (route) => {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      await route.continue({ postData: JSON.stringify({ ...body, expected_digest: WRONG_DIGEST }) });
    },
  );
  // This route is not here to test the content upload - it is here so that a run which has not proved its tamper cannot
  // produce one. It holds an upload rather than judging it on sight, because the check below runs after the click: an
  // upload that arrives first is released by the outcome - continued untouched when the check passed, aborted when it
  // did not. The honest half uploaded before this route existed, so it is not affected by it.
  let guardPassed = false;
  let releaseTheUpload: () => void = () => {};
  const guardSettled = new Promise<void>((resolve) => { releaseTheUpload = resolve; });
  await page.route(
    (url) => url.pathname.startsWith(`/v1/projects/${second}/upload-intents/`) && /\/content$/.test(url.pathname),
    async (route) => {
      await guardSettled;
      if (guardPassed) await route.continue();
      else await route.abort();
    },
  );

  const refused = page.waitForResponse(
    (response) => response.request().method() === "PUT"
      && /\/upload-intents\/[^/]+\/content$/.test(new URL(response.url()).pathname),
    { timeout: 0 },
  );
  // Abandoned on a failure path, where the upload never happens: this settles the wait so a page closed at teardown
  // cannot leave a rejection nobody is listening to. The `await` below still sees it.
  void refused.catch(() => undefined);
  // From here the gate exists, so every exit settles it. The `try` starts before the screen is touched, not after the
  // click: a setup failure or a click that never lands would otherwise leave a held upload waiting on a route nobody
  // resolves. `carriedTheSentinel` is assigned only on the passing path, so any other exit releases the gate as an
  // abort. The wait above is a promise and needs no settlement of its own.
  let carriedTheSentinel = false;
  try {
    await page.setInputFiles('input[type="file"]', fileURLToPath(ARCHIVE_PATH));
    // And the selection has to reach that panel: the archive's name on screen is the proof it did, before the click.
    await expect(page.getByText("express-app.zip")).toBeVisible();
    // Registered here rather than before the selection: a bounded wait's clock starts when it is created, so the time
    // spent choosing the file and waiting for its name to appear on screen would otherwise be spent against the wait
    // for the intent's answer. Nothing between this line and the click can issue that request, so registering here
    // still lands before the request it waits for.
    const intentAnswered = page.waitForResponse(
      (response) => response.request().method() === "POST" && new URL(response.url()).pathname === INTENT(second),
      { timeout: 5_000 },
    );
    // Diagnostic only: the rejection is timestamped where the waiter already swallows it, so it is observed as a
    // microtask the instant the bound expires rather than after the click has settled. It is a runner-side observation
    // of when this process handled the rejection - not a server timestamp, and not the exact instant the bound expired.
    let observedRejectionAt: number | null = null;
    intentAnswered.catch(() => { observedRejectionAt = performance.now(); });
    // Diagnostic only, and only for the null case below: what reached the browser for this project's intents, and
    // when. The listeners observe; they change no request, no response and no assertion.
    let clickStartedAt = 0;
    type IntentEvent = {
      kind: "request" | "response";
      method: string;
      pathname: string;
      atRaw: number;
      fromServiceWorker?: boolean;
    };
    const intentEvents: IntentEvent[] = [];
    // The literals this file knows by name from the route shape. A segment it cannot identify is treated as sensitive
    // and replaced, so an identifier never reaches the log by being one nobody recognised.
    const knownIntentSegments = new Set(["v1", "projects", "upload-intents", "content"]);
    const redactedPath = (pathname: string): string => pathname
      .split("/")
      .map((segment) => {
        if (segment === "") return segment;
        if (segment === second) return "PROJECT";
        return knownIntentSegments.has(segment) ? segment : "<segment>";
      })
      .join("/");
    page.on("request", (sent) => {
      const pathname = new URL(sent.url()).pathname;
      if (!pathname.includes("upload-intents")) return;
      intentEvents.push({ kind: "request", method: sent.method(), pathname: redactedPath(pathname), atRaw: performance.now() });
    });
    page.on("response", (received) => {
      const pathname = new URL(received.url()).pathname;
      if (!pathname.includes("upload-intents")) return;
      intentEvents.push({
        kind: "response",
        method: received.request().method(),
        pathname: redactedPath(pathname),
        atRaw: performance.now(),
        fromServiceWorker: received.fromServiceWorker(),
      });
    });
    clickStartedAt = performance.now();
    await page.getByRole("button", { name: "Upload archive" }).click();
    // The evidence is the request attached to the answer the server gave - Playwright's record of what left the browser,
    // not a string this file built. The wait is bounded, so an intent that never gets an answer - diverted, blocked or
    // lost - fails here by name rather than waiting out the test's timeout.
    let intentAnswer: Response | null = null;
    try {
      intentAnswer = await intentAnswered;
    } catch {
      // No answer inside the bound: named below rather than escaping as a Playwright timeout.
    }
    if (intentAnswer === null) {
      // Diagnostic only. The grace observes only: it does not extend the waiter's acceptance bound and does not accept
      // a late response. The assertion below still fails on the same null the waiter produced, so an answer that
      // arrived after the bound can never turn this case green - the record only says whether one arrived at all.
      const graceStartedAt = performance.now();
      await new Promise((resolve) => setTimeout(resolve, 2_000));
      // Raw timestamps are turned into milliseconds here and only here: the click start is zero until it is assigned,
      // so anything derived through it before that would read as a number this test never measured.
      console.log(`intent diagnostic: ${JSON.stringify({
        observedRejectionMs: observedRejectionAt === null ? null : Math.round(observedRejectionAt - clickStartedAt),
        graceStartMs: Math.round(graceStartedAt - clickStartedAt),
        graceMs: 2_000,
        events: intentEvents.map((event) => ({
          kind: event.kind,
          method: event.method,
          pathname: event.pathname,
          atMs: Math.round(event.atRaw - clickStartedAt),
          fromServiceWorker: event.fromServiceWorker,
        })),
      })}`);
    }
    expect(intentAnswer, "the intent request got no answer, so no wrong digest was declared").not.toBeNull();
    let sentBody: { expected_digest?: string } | null = null;
    let bodyReadFailed = false;
    try {
      sentBody = (intentAnswer as Response).request().postDataJSON() as { expected_digest?: string } | null;
    } catch {
      // A boolean, not the parse error: a JSON error can quote the input it choked on, and that input is the body the
      // digest travels in. Nothing taken from the body reaches a message or a log line on any path.
      bodyReadFailed = true;
    }
    expect(bodyReadFailed, "the intent request's body could not be read, so no wrong digest was declared").toBe(false);
    carriedTheSentinel = sentBody?.expected_digest === WRONG_DIGEST;
    expect(carriedTheSentinel, "the intent request the server answered did not declare the sentinel, so this case would " +
      "be judging an honest intent").toBe(true);
  } finally {
    // The outcome releases any upload this case is holding: continued when the check passed, aborted when it did not.
    guardPassed = carriedTheSentinel;
    releaseTheUpload();
  }
  const answer = await refused;
  // Where the comparison really happens: `modules/ingestion/service.py:191-193` compares the body's size and digest with
  // the intent's declared ones and raises `Unprocessable` - so the refusal arrives on the content upload as a 422, not
  // at finalize. (Finalize has a second gate of its own, `store.get_verified` with a `digest_mismatch` reject, which
  // this case never reaches.) Pinning the status is the point: a looser "not ok" would pass on a server that refused
  // for the wrong reason.
  expect(answer.ok(), `the server accepted a wrong digest: ${answer.status()}`).toBe(false);
  expect(answer.status(), "the content upload is where the declared digest is compared").toBe(422);
  expect(((await answer.json()) as { code?: string }).code).toBe("unprocessable");

  // The screen is not the evidence here. The upload panel is rendered without a `key` (`GitHubIntakePage.tsx:59`), so
  // its success state travels with the component instance across a project change and "Upload stored" can be on screen
  // for a project that has nothing stored. The fact is the server's: the refused project has no artifact.
  const stored = await page.request.get(`${API}/v1/projects/${second}/artifacts`);
  expect(stored.ok(), `listing the refused project's artifacts answered ${stored.status()}`).toBe(true);
  expect(((await stored.json()) as { items: unknown[] }).items, "a refused upload stored nothing").toHaveLength(0);
});
