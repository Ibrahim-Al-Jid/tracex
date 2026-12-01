import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../api/client";
import { AppProviders, createQueryClient } from "./providers";
import { createTestRouter } from "./router";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && !handlers[key] ? SESSION.clone() : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls, router, queryClient, f };
}

const unauth = json(401, { code: "unauthenticated", message: "Sign in required." });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };

describe("routing and session guard", () => {
  it("shows the public home page with a server-side sign-in link", async () => {
    setup("/", {});
    expect((await screen.findByText("Sign in")).getAttribute("href")).toBe("/auth/login");
  });

  it("redirects a signed-out deep link to the home page", async () => {
    const { router } = setup("/projects/p1/overview", { "GET /v1/session": unauth });
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("reloads a private deep link and renders it when signed in", async () => {
    setup("/projects/p1/overview", { "GET /v1/projects/p1": json(200, project) });
    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
  });

  it("shows a not-found page for unknown routes", async () => {
    setup("/nope", {});
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });

  it("shows a permission-style message when the project is not accessible", async () => {
    setup("/projects/other/overview", { "GET /v1/projects/other": json(404, { code: "not_found", message: "Not found." }) });
    expect((await screen.findByRole("alert")).textContent).toContain("does not exist or you do not have access");
  });

  it("shows a safe error with the request reference when the session check fails", async () => {
    setup("/projects", { "GET /v1/session": json(500, { code: "internal_error", message: "x", request_id: "abc" }) });
    expect((await screen.findByRole("alert")).textContent).toContain("abc");
  });
});

describe("projects", () => {
  it("lists projects and creates one with the CSRF header", async () => {
    let created: RequestInit | null = null;
    const { calls } = setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], limit: 50, offset: 0 }),
      "POST /v1/projects": (init) => { created = init; return json(201, { ...project, id: "p2", name: "Beta" }); },
    });
    expect(await screen.findByRole("link", { name: "Alpha" })).toHaveAttribute("href", "/projects/p1/overview");
    await userEvent.type(screen.getByLabelText("Project name"), "Beta");
    await userEvent.click(screen.getByRole("button", { name: "New Project" }));
    await waitFor(() => expect(created).not.toBeNull());
    expect((created as unknown as RequestInit).headers).toMatchObject({ "X-CSRF-Token": "tok" });
    expect(JSON.parse((created as unknown as RequestInit).body as string)).toEqual({ name: "Beta" });
    await waitFor(() => expect(calls.filter((c) => c === "GET /v1/projects").length).toBe(2));
  });

  it("validates the name before any request is sent", async () => {
    const { calls } = setup("/projects", { "GET /v1/projects": json(200, { items: [], limit: 50, offset: 0 }) });
    await screen.findByText(/No projects yet/);
    await userEvent.click(screen.getByRole("button", { name: "New Project" }));
    expect(await screen.findByText("Enter a project name.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });
});

describe("settings and model connections", () => {
  it("lists connections with the Blueprint state names and revokes one", async () => {
    const { calls } = setup("/settings", {
      "GET /v1/model-connections": json(200, { items: [{ id: "c1", provider: "fake", status: "ready", created_at: "" }] }),
      "DELETE /v1/model-connections/c1": json(204, null),
    });
    expect(await screen.findByText("ready")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Revoke fake connection" }));
    await waitFor(() => expect(calls).toContain("DELETE /v1/model-connections/c1"));
  });

  it("validates the key client-side and never stores it in browser storage", async () => {
    let body = "";
    setup("/settings", {
      "GET /v1/model-connections": json(200, { items: [] }),
      "POST /v1/model-connections": (init) => { body = init.body as string; return json(201, { id: "c2", provider: "fake", status: "ready", created_at: "" }); },
    });
    await screen.findByText("No model connections.");
    await userEvent.type(screen.getByLabelText("API key"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Add connection" }));
    expect(await screen.findByText("A key has at least 8 characters.")).toBeInTheDocument();
    expect(body).toBe("");
    await userEvent.clear(screen.getByLabelText("API key"));
    await userEvent.type(screen.getByLabelText("API key"), "sk-test-123456");
    await userEvent.click(screen.getByRole("button", { name: "Add connection" }));
    await waitFor(() => expect(JSON.parse(body)).toEqual({ provider: "fake", api_key: "sk-test-123456" }));
    expect(JSON.stringify({ ...localStorage })).not.toContain("sk-test");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("sk-test");
    await waitFor(() => expect(screen.getByLabelText("API key")).toHaveValue(""));
  });
});

describe("sign out", () => {
  it("revokes the session, clears the cache and returns to the home page", async () => {
    const { router, queryClient, calls } = setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], limit: 50, offset: 0 }),
      "POST /v1/logout": json(204, null),
    });
    await screen.findByRole("link", { name: "Alpha" });
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(calls).toContain("POST /v1/logout");
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
  });
});
