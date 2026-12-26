import { ApiError } from "./errors";
import { deleteProject, renameProject, restoreProject } from "../../modules/projects/api";
import { getEvidence, listEvidence } from "../../modules/assessments/evidence/api";
import { getFinding, listFindings } from "../../modules/assessments/findings/api";
import { createApiClient } from "../../modules/authentication/api";

function res(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers });
}

describe("ApiClient", () => {
  it("does not send a CSRF header on GET", async () => {
    const f = vi.fn().mockResolvedValue(res(200, { items: [] }));
    await createApiClient(f).request("GET", "/v1/projects");
    expect(f.mock.calls[0]![1].headers["X-CSRF-Token"]).toBeUndefined();
    expect(f.mock.calls[0]![1].credentials).toBe("same-origin");
  });

  it("asks for the session token once when two mutations start together on a cold client", async () => {
    const f = vi.fn().mockImplementation(async (path: string) => {
      if (path === "/v1/session") {
        await Promise.resolve();
        return res(200, { csrf_token: "tok1" });
      }
      return res(201, { id: "1" });
    });
    const c = createApiClient(f);
    await Promise.all([
      c.request("POST", "/v1/projects", { name: "a" }),
      c.request("POST", "/v1/projects", { name: "b" }),
    ]);
    expect(f.mock.calls.filter((call) => call[0] === "/v1/session")).toHaveLength(1);
  });

  it("fetches the session token once and sends it on mutations", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "tok1" }))
      .mockResolvedValue(res(201, { id: "1" }));
    const c = createApiClient(f);
    await c.request("POST", "/v1/projects", { name: "a" });
    await c.request("POST", "/v1/projects", { name: "b" });
    expect(f).toHaveBeenCalledTimes(3);
    expect(f.mock.calls[1]![1].headers["X-CSRF-Token"]).toBe("tok1");
    expect(f.mock.calls[2]![1].headers["X-CSRF-Token"]).toBe("tok1");
  });

  it("sends a fresh Idempotency-Key on mutations and none on GET", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(201, { id: "1" }));
    const c = createApiClient(f);
    await c.request("POST", "/v1/projects", { name: "a" });
    await c.request("POST", "/v1/projects", { name: "b" });
    await c.request("GET", "/v1/projects");
    const first = f.mock.calls[1]![1].headers["Idempotency-Key"];
    const second = f.mock.calls[2]![1].headers["Idempotency-Key"];
    expect(typeof first).toBe("string");
    expect(first).toHaveLength(36);
    expect(first).not.toBe(second);
    expect(f.mock.calls[3]![1].headers["Idempotency-Key"]).toBeUndefined();
  });

  it("reuses the key the caller supplies for the same intent", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(201, { id: "1" }));
    const c = createApiClient(f);
    await c.request("POST", "/v1/projects", { name: "a" }, {}, false, undefined, "intent-1");
    await c.request("POST", "/v1/projects", { name: "a" }, {}, false, undefined, "intent-1");
    expect(f.mock.calls[1]![1].headers["Idempotency-Key"]).toBe("intent-1");
    expect(f.mock.calls[2]![1].headers["Idempotency-Key"]).toBe("intent-1");
  });

  it("sends a mutation once more when the connection dropped, on the same key", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(res(201, { id: "1" }));
    const c = createApiClient(f);
    await expect(c.request("POST", "/v1/projects", { name: "a" })).resolves.toEqual({ id: "1" });
    const attempts = f.mock.calls.filter((call) => call[0] !== "/v1/session");
    expect(attempts).toHaveLength(2);
    const keys = attempts.map((call) => (call[1]?.headers as Record<string, string>)["Idempotency-Key"]);
    // One key for the logical operation: the second attempt carries the first one's, so the server replays rather
    // than writing a second row.
    expect(keys[0]).toBe(keys[1]);
    expect(keys[0]).toMatch(/^[\w-]{8,128}$/);
  });

  it("sends a mutation once more when the service says it is busy, on the same key", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValueOnce(res(503, { code: "unavailable", message: "The service is busy; retry shortly.", request_id: "r1", retryable: true }))
      .mockResolvedValue(res(202, { id: "1" }));
    const c = createApiClient(f);
    await expect(c.request("POST", "/v1/projects/p1/scans", { asset_id: "a" })).resolves.toEqual({ id: "1" });
    const attempts = f.mock.calls.filter((call) => call[0] !== "/v1/session");
    expect(attempts).toHaveLength(2);
    expect((attempts[0]![1]?.headers as Record<string, string>)["Idempotency-Key"])
      .toBe((attempts[1]![1]?.headers as Record<string, string>)["Idempotency-Key"]);
  });

  it("does not send a refused mutation again, and does not retry a read", async () => {
    const conflict = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(409, { code: "conflict", message: "Nope", request_id: "r1", retryable: false }));
    await expect(createApiClient(conflict).request("POST", "/v1/projects", { name: "a" }))
      .rejects.toMatchObject({ status: 409 });
    // A refusal the server answered is final: one attempt, so nothing is written twice.
    expect(conflict.mock.calls.filter((call) => call[0] !== "/v1/session")).toHaveLength(1);

    const dropped = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    // A read carries no key, so a second attempt could not be told apart from the first: it fails where it failed.
    await expect(createApiClient(dropped).request("GET", "/v1/projects")).rejects.toBeInstanceOf(TypeError);
    expect(dropped).toHaveBeenCalledTimes(1);
  });

  it("does not send a busy mutation again when the server does not say a retry would help", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(503, { code: "unavailable", message: "No capacity for this request.", request_id: "r1", retryable: false }));
    await expect(createApiClient(f).request("POST", "/v1/projects", { name: "a" }))
      .rejects.toMatchObject({ status: 503, retryable: false });
    expect(f.mock.calls.filter((call) => call[0] !== "/v1/session")).toHaveLength(1);
  });

  it("turns error envelopes into ApiError", async () => {
    const f = vi.fn().mockResolvedValue(res(409, { code: "conflict", message: "Nope", request_id: "r1", retryable: false }));
    await expect(createApiClient(f).request("GET", "/x")).rejects.toMatchObject({ status: 409, code: "conflict", requestId: "r1" });
  });

  it("handles non-JSON errors safely and forgets the token on 401", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValueOnce(new Response("<html>", { status: 502, headers: { "X-Request-Id": "hdr" } }))
      .mockResolvedValueOnce(res(401, { code: "unauthenticated", message: "Sign in required." }))
      .mockResolvedValueOnce(res(200, { csrf_token: "t2" }))
      .mockResolvedValue(res(204, undefined));
    const c = createApiClient(f);
    const err = await c.request("POST", "/a", {}).catch((e) => e as ApiError);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 502, code: "unknown_error", requestId: "hdr" });
    await c.request("GET", "/b").catch(() => undefined);
    await c.request("POST", "/c", {});
    expect(f.mock.calls[3]![0]).toBe("/v1/session");
  });

  it("asks the findings and evidence routes for one review, with the cursor the caller holds", async () => {
    const f = vi.fn().mockResolvedValue(res(200, { items: [], next_cursor: null, scan_state: "completed" }));
    const c = createApiClient(f);
    await listFindings(c, "p 1", "s1");
    await listFindings(c, "p1", "s1", { limit: 50, cursor: "cur-2" });
    await listFindings(c, "p1", "s1", { cursor: null });
    await listEvidence(c, "p1", "s1", { limit: 10 });
    await getFinding(c, "p1", "s1", "f1");
    await getEvidence(c, "p1", "s1", "e1");
    expect(f.mock.calls.map((call) => call[0])).toEqual([
      "/v1/projects/p%201/scans/s1/findings",
      "/v1/projects/p1/scans/s1/findings?limit=50&cursor=cur-2",
      "/v1/projects/p1/scans/s1/findings",
      "/v1/projects/p1/scans/s1/evidence?limit=10",
      "/v1/projects/p1/scans/s1/findings/f1",
      "/v1/projects/p1/scans/s1/evidence/e1",
    ]);
  });

  it("renames, deletes and restores a project on its own route", async () => {
    const f = vi.fn().mockResolvedValue(res(200, { id: "p 1", name: "Beta", state: "active", created_at: "2026-12-01T09:14:00Z" }));
    const c = createApiClient(f);
    await renameProject(c, "p 1", "Beta");
    await deleteProject(c, "p1");
    await restoreProject(c, "p1");
    const mutations = f.mock.calls.filter((call) => call[0] !== "/v1/session");
    expect(mutations.map((call) => [call[1]?.method, call[0]])).toEqual([
      ["PATCH", "/v1/projects/p%201"],
      ["DELETE", "/v1/projects/p1"],
      ["POST", "/v1/projects/p1/restore"],
    ]);
    expect(JSON.parse(String(mutations[0]![1]?.body))).toEqual({ name: "Beta" });
    // Every mutation carries the idempotency key the API requires, so a retry cannot delete twice.
    for (const call of mutations) expect((call[1]?.headers as Record<string, string>)["Idempotency-Key"]).toMatch(/^[\w-]{8,128}$/);
  });

  it("rejects a cross-origin upload before reading or sending a session token", async () => {
    const fetch = vi.fn();
    const client = createApiClient(fetch);
    await expect(client.upload("https://other.example.test/content", new Blob(), "application/zip"))
      .rejects.toMatchObject({ code: "invalid_request_url" });
    expect(fetch).not.toHaveBeenCalled();
  });

  it("discards a reply from a previous session even when the transport still resolves it", async () => {
    let respond!: (response: Response) => void;
    const fetch = vi.fn(() => new Promise<Response>((resolve) => { respond = resolve; }));
    const client = createApiClient(fetch);
    const reading = client.get("/v1/projects");
    client.reset();
    respond(res(200, { items: [{ name: "Old account project" }] }));
    await expect(reading).rejects.toMatchObject({ name: "AbortError" });
  });

  it("forwards cancellation from the caller to a read", async () => {
    const controller = new AbortController();
    let requestSignal: AbortSignal | null | undefined;
    const fetch: typeof globalThis.fetch = async (_input, init) => {
      requestSignal = init?.signal;
      controller.abort();
      return res(200, {});
    };
    await expect(createApiClient(fetch).get("/v1/projects", controller.signal)).rejects.toMatchObject({ name: "AbortError" });
    expect(requestSignal?.aborted).toBe(true);
  });
  it("keeps the server's error code, message and request id on a document download", async () => {
    const f = vi.fn().mockResolvedValue(
      res(409, { code: "report_not_ready", message: "The report is still being written.", request_id: "req-9" }),
    );
    const c = createApiClient(f);
    await expect(c.getDocument("/v1/projects/p/scans/s/export")).rejects.toMatchObject({
      status: 409,
      code: "report_not_ready",
      message: "The report is still being written.",
      requestId: "req-9",
    });
  });

  it("carries the download header's name back with the bytes, and null when the route sends none", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(new Response("x", { status: 200, headers: { "Content-Disposition": 'attachment; filename="tracex-r-42.sarif"' } }))
      .mockResolvedValueOnce(new Response("x", { status: 200 }));
    const c = createApiClient(f);
    await expect(c.getDocumentWithName("/v1/projects/p/scans/s/report.sarif")).resolves.toMatchObject({ filename: "tracex-r-42.sarif" });
    // The header is optional in the contract: a route that sends none is a document with no name, not a failure.
    await expect(c.getDocumentWithName("/v1/projects/p/scans/s/report.sarif")).resolves.toMatchObject({ filename: null });
  });

  it("falls back to the export copy when the failure body is not the error shape", async () => {
    const f = vi.fn().mockResolvedValue(new Response("not json", { status: 500 }));
    const c = createApiClient(f);
    await expect(c.getDocument("/v1/projects/p/scans/s/export")).rejects.toMatchObject({
      status: 500,
      code: "export_failed",
      message: "The report could not be downloaded.",
    });
  });

});

describe("ApiClient upload retry", () => {
  class FakeXhr {
    static instances: FakeXhr[] = [];
    upload: { onprogress: ((event: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
    status = 0;
    responseText = "";
    withCredentials = false;
    headers: Record<string, string> = {};
    onload: (() => void) | null = null;
    onloadend: (() => void) | null = null;
    onabort: (() => void) | null = null;
    onerror: (() => void) | null = null;
    constructor() { FakeXhr.instances.push(this); }
    open(): void {}
    setRequestHeader(name: string, value: string): void { this.headers[name] = value; }
    addEventListener(): void {}
    removeEventListener(): void {}
    send(): void {}
    abort(): void {}
  }

  function coldClient() {
    const fetch = vi.fn().mockResolvedValue(res(200, { csrf_token: "tok1" }));
    return createApiClient(fetch);
  }

  beforeEach(() => {
    FakeXhr.instances = [];
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
  });

  afterEach(() => { vi.unstubAllGlobals(); });

  it("resends once on a transport failure, with the same idempotency key", async () => {
    const client = coldClient();
    const progress: number[] = [];
    const sending = client.upload("/v1/projects/p1/upload-intents/i1/content", new Blob(["x"]), "application/zip", (p) => progress.push(p));
    await vi.waitFor(() => expect(FakeXhr.instances).toHaveLength(1));
    FakeXhr.instances[0]!.onerror?.();
    await vi.waitFor(() => expect(FakeXhr.instances).toHaveLength(2));
    const second = FakeXhr.instances[1]!;
    second.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 });
    second.status = 204;
    second.onload?.();
    await sending;
    expect(FakeXhr.instances[0]!.headers["Idempotency-Key"]).toBe(second.headers["Idempotency-Key"]);
    expect(progress).toEqual([50]);
  });

  it("does not retry a status the server chose", async () => {
    const client = coldClient();
    const sending = client.upload("/v1/projects/p1/upload-intents/i1/content", new Blob(["x"]), "application/zip");
    await vi.waitFor(() => expect(FakeXhr.instances).toHaveLength(1));
    const first = FakeXhr.instances[0]!;
    first.status = 413;
    first.responseText = JSON.stringify({ code: "too_large", message: "Too large." });
    first.onload?.();
    await expect(sending).rejects.toMatchObject({ status: 413 });
    expect(FakeXhr.instances).toHaveLength(1);
  });
});

describe("ApiClient.postDocument", () => {
  const body = new Blob(['{"openapi":"3.0.3"}'], { type: "application/json" });
  const path = "/v1/projects/p1/assets/a1/contracts?label=v1";

  it("sends the blob as the body itself, with the CSRF token and a key, and answers with the parsed JSON", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(201, { digest: "abc", size_bytes: 20 }));
    const c = createApiClient(f);
    await expect(c.postDocument(path, body)).resolves.toEqual({ digest: "abc", size_bytes: 20 });

    const [, init] = f.mock.calls[1]!;
    expect(init.method).toBe("POST");
    // The bytes go out as they were read: a stringify here would change what the server digests.
    expect(init.body).toBe(body);
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.headers["X-CSRF-Token"]).toBe("t");
    expect(init.headers["Idempotency-Key"]).toMatch(/^[\w-]{8,128}$/);
    expect(init.credentials).toBe("same-origin");
  });

  it("keeps the server's code, message and reference from a refusal", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(413, { code: "too_large", message: "The document is larger than this server accepts.", request_id: "r9", retryable: false }));
    const c = createApiClient(f);
    await expect(c.postDocument(path, body)).rejects.toMatchObject({
      status: 413, code: "too_large", message: "The document is larger than this server accepts.", requestId: "r9", retryable: false,
    });
  });

  it("sends the document once more on a dropped connection, on the same key, and not after a refusal", async () => {
    const dropped = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(res(201, { digest: "abc" }));
    await expect(createApiClient(dropped).postDocument(path, body)).resolves.toEqual({ digest: "abc" });
    const attempts = dropped.mock.calls.filter((call) => call[0] !== "/v1/session");
    expect(attempts).toHaveLength(2);
    const keys = attempts.map((call) => (call[1].headers as Record<string, string>)["Idempotency-Key"]);
    // One key for the logical operation, so the server replays the first answer instead of storing a second copy.
    expect(keys[0]).toBe(keys[1]);

    const refused = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValue(res(422, { code: "validation_error", message: "Malformed.", request_id: "r1", retryable: false }));
    await expect(createApiClient(refused).postDocument(path, body)).rejects.toMatchObject({ status: 422 });
    expect(refused.mock.calls.filter((call) => call[0] !== "/v1/session")).toHaveLength(1);
  });
});
