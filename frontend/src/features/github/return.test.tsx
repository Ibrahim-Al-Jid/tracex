import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router.eager";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T00:00:00Z" };
const installation = {
  id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" },
  state: "active", created_at: "2026-12-01T00:00:00Z",
};
const account = {
  installation_id: "188919860", account_login: "acme", account_type: "Organization",
  permissions: { contents: "read", metadata: "read" }, suspended: false, registered: true, claimed: true, read_only: true,
};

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
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
  return { calls };
}

const list = () => ({
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/github/available-installations": json(200, { items: [account] }),
});

describe("github return", () => {
  it("registers what GitHub just granted and offers the projects to import into", async () => {
    let body: unknown = null;
    const { calls } = setup("/projects?installation_id=188919860", {
      ...list(),
      "POST /v1/github/installations": (init) => {
        body = JSON.parse(init.body as string);
        return json(201, installation);
      },
    });

    await waitFor(() => expect(body).toEqual({ installation_id: "188919860" }));
    // The account is named the way GitHub names it, and the next step is a project, not another form.
    expect(await screen.findByText(/acme is connected\. Choose a project to import a repository into\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Import into Alpha" })).toHaveAttribute("href", "/projects/p1/intake");
    // The id is taken out of the address, and the registration happens once.
    expect(calls.filter((c) => c === "POST /v1/github/installations")).toHaveLength(1);
  });

  it("says what to do when the return cannot be registered", async () => {
    setup("/projects?installation_id=188919860", {
      ...list(),
      "POST /v1/github/installations": () => json(502, {
        code: "github_unavailable", message: "GitHub could not be reached.", request_id: "req-9",
      }),
    });

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("GitHub could not be reached");
    expect(screen.getByText(/under connection troubleshooting/)).toBeInTheDocument();
  });

  it("registers nothing when there is no return", async () => {
    const { calls } = setup("/projects", list());
    expect((await screen.findAllByRole("link", { name: "Alpha" })).length).toBeGreaterThan(0);
    expect(calls).not.toContain("POST /v1/github/installations");
    expect(screen.queryByRole("heading", { name: "GitHub" })).toBeNull();
  });

  it("can be dismissed once the person has read it", async () => {
    setup("/projects?installation_id=188919860", {
      ...list(),
      "POST /v1/github/installations": json(201, installation),
    });

    expect(await screen.findByText(/acme is connected/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/acme is connected/)).toBeNull();
  });
});
