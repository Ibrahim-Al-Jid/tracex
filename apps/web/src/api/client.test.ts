import { ApiClient, ApiError, getEvidence, getFinding, listEvidence, listFindings } from "./client";

function res(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers });
}

describe("ApiClient", () => {
  it("does not send a CSRF header on GET", async () => {
    const f = vi.fn().mockResolvedValue(res(200, { items: [] }));
    await new ApiClient(f).request("GET", "/v1/projects");
    expect(f.mock.calls[0]![1].headers["X-CSRF-Token"]).toBeUndefined();
    expect(f.mock.calls[0]![1].credentials).toBe("same-origin");
  });

  it("fetches the session token once and sends it on mutations", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "tok1" }))
      .mockResolvedValue(res(201, { id: "1" }));
    const c = new ApiClient(f);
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
    const c = new ApiClient(f);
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

  it("turns error envelopes into ApiError", async () => {
    const f = vi.fn().mockResolvedValue(res(409, { code: "conflict", message: "Nope", request_id: "r1", retryable: false }));
    await expect(new ApiClient(f).request("GET", "/x")).rejects.toMatchObject({ status: 409, code: "conflict", requestId: "r1" });
  });

  it("handles non-JSON errors safely and forgets the token on 401", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { csrf_token: "t" }))
      .mockResolvedValueOnce(new Response("<html>", { status: 502, headers: { "X-Request-Id": "hdr" } }))
      .mockResolvedValueOnce(res(401, { code: "unauthenticated", message: "Sign in required." }))
      .mockResolvedValueOnce(res(200, { csrf_token: "t2" }))
      .mockResolvedValue(res(204, undefined));
    const c = new ApiClient(f);
    const err = await c.request("POST", "/a", {}).catch((e) => e as ApiError);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 502, code: "unknown_error", requestId: "hdr" });
    await c.request("GET", "/b").catch(() => undefined);
    await c.request("POST", "/c", {});
    expect(f.mock.calls[3]![0]).toBe("/v1/session");
  });

  it("asks the findings and evidence routes for one review, with the cursor the caller holds", async () => {
    const f = vi.fn().mockResolvedValue(res(200, { items: [], next_cursor: null, scan_state: "completed" }));
    const c = new ApiClient(f);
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
});
