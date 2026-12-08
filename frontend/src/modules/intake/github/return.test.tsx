import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T00:00:00Z" };
function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
  return { calls };
}

const list = () => ({
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/github/installations": json(200, { items: [], next_cursor: null }),
  "GET /v1/github/available-installations": json(200, { items: [] }),
});

describe("github return", () => {
  it("confirms the connection the server registered", async () => {
    const { calls } = setup("/settings/github?github_connection=g1", list());
    expect(await screen.findByText(/GitHub is connected/)).toBeInTheDocument();
    expect(calls).not.toContain("POST /v1/github/installations");
  });

  it("explains a failed callback", async () => {
    setup("/settings/github?github_error=github_authorization_failed", list());
    expect(await screen.findByRole("alert")).toHaveTextContent("GitHub authorization could not be verified");
  });

  it("does not register an installation id from the address", async () => {
    const { calls } = setup("/projects?installation_id=188919860", list());
    expect((await screen.findAllByRole("link", { name: "Alpha" })).length).toBeGreaterThan(0);
    expect(calls).not.toContain("POST /v1/github/installations");
    expect(screen.queryByText(/GitHub is connected/)).toBeNull();
  });
});
