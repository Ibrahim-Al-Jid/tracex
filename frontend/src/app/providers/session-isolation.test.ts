import { QueryObserver } from "@tanstack/react-query";
import { createApiClient, getSession } from "../../modules/authentication/api";
import { sessionKey } from "../../modules/authentication/session-cache";
import { createQueryClient } from "./providers";

const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

describe("account cache boundaries", () => {
  it("clears the previous account and discards its pending request when the cookie changes", async () => {
    let account = "first";
    let finishOldRequest!: (value: Response) => void;
    const client = createApiClient(async (path) => {
      if (path === "/v1/session") return response({ account_id: account, csrf_token: "synthetic" });
      return new Promise<Response>((resolve) => { finishOldRequest = resolve; });
    });
    const cache = createQueryClient();
    const session = () => cache.fetchQuery({
      queryKey: sessionKey,
      queryFn: ({ signal }) => getSession(client, signal),
      staleTime: 0,
    });

    await session();
    const projects = ["account", "first", "projects"];
    cache.setQueryData(projects, { items: [{ name: "Old project" }] });
    const oldRequest = client.get("/v1/projects");
    const discarded = expect(oldRequest).rejects.toMatchObject({ name: "AbortError" });
    account = "second";
    await expect(session()).resolves.toMatchObject({ account_id: "second" });
    finishOldRequest(response({ items: [{ name: "Late project" }] }));
    await discarded;

    expect(cache.getQueryData(projects)).toBeUndefined();
    expect(cache.getQueryData(sessionKey)).toMatchObject({ account_id: "second" });
  });

  it("drops account data when rechecking the session confirms expiration", async () => {
    const client = createApiClient(async () => response({ code: "unauthenticated" }, 401));
    const cache = createQueryClient();
    const projects = ["account", "expired", "projects"];
    cache.setQueryData(projects, { items: [{ name: "Expired account project" }] });

    await expect(cache.fetchQuery({
      queryKey: sessionKey,
      queryFn: ({ signal }) => getSession(client, signal),
      retry: false,
    })).rejects.toMatchObject({ status: 401 });
    expect(cache.getQueryData(projects)).toBeUndefined();
  });

  it("shares one session recheck across overlapping unauthorized responses", async () => {
    const cache = createQueryClient();
    const session = { account_id: "first", csrf_token: "synthetic" };
    cache.setQueryData(sessionKey, session);
    let resolveSession!: (value: typeof session) => void;
    const queryFn = vi.fn(() => new Promise<typeof session>((resolve) => { resolveSession = resolve; }));
    const observer = new QueryObserver(cache, { queryKey: sessionKey, queryFn, staleTime: Infinity });
    const unsubscribe = observer.subscribe(() => {});

    try {
      const client = createApiClient(async () => response({ code: "unauthenticated" }, 401));
      const unauthorized = (path: string) => cache.fetchQuery({
        queryKey: ["account", "first", path],
        queryFn: ({ signal }) => client.get(path, signal),
        retry: false,
      });
      await expect(unauthorized("/v1/projects")).rejects.toMatchObject({ status: 401 });
      await expect(unauthorized("/v1/account")).rejects.toMatchObject({ status: 401 });
      expect(queryFn).toHaveBeenCalledTimes(1);
      resolveSession(session);
      await observer.refetch({ cancelRefetch: false });
    } finally {
      unsubscribe();
    }
  });
});
