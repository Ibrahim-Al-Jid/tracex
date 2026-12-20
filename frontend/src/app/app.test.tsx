import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../modules/authentication/api";
import { AppProviders, createQueryClient } from "./providers/providers";
import { createTestRouter } from "./router/router.eager";
import { accountBody, json, MIB } from "../testing/http";

type Handler = (init: RequestInit) => Response;
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    // Every screen that holds an archive input reads the account for the size limit it states, so this answers by
    // default and a test that cares about the limit overrides it.
    const fallback = key === "GET /v1/session" ? SESSION.clone() : key === "GET /v1/account" ? json(200, accountBody()) : undefined;
    const h = !handlers[key] ? fallback : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls, router, queryClient, f };
}

/** Screen queries stay inside the main landmark: the shell also lists recent projects. */
const inMain = async () => within(await screen.findByRole("main"));

const unauth = json(401, { code: "unauthenticated", message: "Sign in required." });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };

describe("routing and session guard", () => {
  it("shows the dedicated public login page with the sign-in form", async () => {
    setup("/login", {});
    expect(await screen.findByLabelText("Username or email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
  });

  it("redirects a signed-out deep link to the login page", async () => {
    const { router } = setup("/projects/p1/overview", { "GET /v1/session": unauth });
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  });

  it("returns to the deep link it was turned away from after signing in", async () => {
    let signedIn = false;
    const { router } = setup("/projects/p1/overview", {
      "GET /v1/session": () => (signedIn ? SESSION.clone() : unauth.clone()),
      "POST /auth/login": () => { signedIn = true; return json(200, {}); },
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
      "GET /v1/model-connections": json(200, { items: [] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
    });
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    await userEvent.type(await screen.findByLabelText("Username or email"), "ahmed");
    await userEvent.type(screen.getByLabelText("Password"), "secret123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/p1/overview"));
    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
  });

  it("reloads a private deep link and renders it when signed in", async () => {
    setup("/projects/p1/overview", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
      "GET /v1/model-connections": json(200, { items: [] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
    });
    expect(await screen.findByRole("heading", { name: "Alpha" })).toBeInTheDocument();
  });

  it("shows a not-found page for unknown routes", async () => {
    setup("/nope", {});
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });

  it("shows a permission-style message when the project is not accessible", async () => {
    setup("/projects/other/overview", { "GET /v1/projects/other": json(404, { code: "not_found", message: "Not found." }) });
    const notice = await screen.findByText(/does not exist or you do not have access/);
    expect(notice.closest('[role="status"]')).not.toBeNull();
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
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
      "POST /v1/projects": (init) => { created = init; return json(201, { ...project, id: "p2", name: "Beta" }); },
      "GET /v1/projects/p2": json(200, { ...project, id: "p2", name: "Beta" }),
      "GET /v1/projects/p2/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/projects/p2/scans": json(200, { items: [], next_cursor: null }),
      "GET /v1/model-connections": json(200, { items: [] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
    });
    expect(await (await inMain()).findByRole("link", { name: /^Alpha\b/ })).toHaveAttribute("href", "/projects/p1/overview");
    // The form is not sitting open beside a list of projects: it is asked for.
    await userEvent.click(screen.getByRole("button", { name: "Add project" }));
    await userEvent.type(screen.getByLabelText("Project name"), "Beta");
    await userEvent.click(screen.getByText("Create project", { selector: "button" }));
    await waitFor(() => expect(created).not.toBeNull());
    expect((created as unknown as RequestInit).headers).toMatchObject({ "X-CSRF-Token": "tok" });
    expect(JSON.parse((created as unknown as RequestInit).body as string)).toEqual({ name: "Beta" });
    await waitFor(() => expect(calls.filter((c) => c === "GET /v1/projects").length).toBe(2));
    // Creating opens the new project's workspace, so the next step is a scan rather than an empty list (TRX-02).
    expect(await (await inMain()).findByRole("heading", { name: "Input" })).toBeInTheDocument();
    expect(calls).toContain("GET /v1/projects/p2");
  });

  it("validates the name before any request is sent", async () => {
    const { calls } = setup("/projects", { "GET /v1/projects": json(200, { items: [], next_cursor: null }) });
    await userEvent.click(await screen.findByRole("button", { name: "Add project" }));
    await userEvent.type(await screen.findByLabelText("Project name"), "   ");
    await userEvent.click(screen.getByText("Create project", { selector: "button" }));
    expect(await screen.findByText("Enter a project name.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });
});

describe("workspace home", () => {
  it("states the archive limit the account serves on the scan target, not a copy of it", async () => {
    setup("/home", {
      "GET /v1/projects": json(200, { items: [], next_cursor: null }),
      "GET /v1/account": json(200, accountBody(5 * MIB)),
    });
    expect(await screen.findByText("ZIP · up to 5 MiB")).toBeInTheDocument();
  });
});

describe("settings and model connections", () => {
  it("lists connections with the Blueprint state names and revokes one", async () => {
    const { calls } = setup("/settings/models", {
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
      "GET /v1/model-connections": json(200, { items: [{ id: "c1", provider: "fake", status: "ready", created_at: "" }] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
      "DELETE /v1/model-connections/c1": json(204, null),
    });
    expect(await screen.findByText("ready")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Revoke fake connection" }));
    await waitFor(() => expect(calls).toContain("DELETE /v1/model-connections/c1"));
  });

  it("verifies a saved OpenRouter connection in Settings", async () => {
    const connection = { id: "router1", provider: "openrouter", created_at: "" };
    let status = "pending_verification";
    const { calls } = setup("/settings/models", {
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
      "GET /v1/model-connections": () => json(200, { items: [{ ...connection, status }] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
      "POST /v1/model-connections/router1/verify": () => {
        status = "ready";
        return json(200, { ...connection, status, capability: {} });
      },
    });
    const verify = await screen.findByRole("button", { name: "Verify openrouter connection" });
    await userEvent.click(verify);
    expect(await screen.findByText("ready")).toBeInTheDocument();
    expect(calls).toContain("POST /v1/model-connections/router1/verify");
  });

  it("rotates an OpenRouter key and verifies the replacement", async () => {
    const connection = { id: "router1", provider: "openrouter", created_at: "" };
    let status = "invalid";
    let rotationBody: unknown;
    const { calls } = setup("/settings/models", {
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
      "GET /v1/model-connections": () => json(200, { items: [{ ...connection, status }] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
      "POST /v1/model-connections/router1/rotate": (init) => {
        rotationBody = JSON.parse(init.body as string);
        status = "pending_verification";
        return json(200, { ...connection, status });
      },
      "POST /v1/model-connections/router1/verify": () => {
        status = "ready";
        return json(200, { ...connection, status, capability: {} });
      },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Rotate key for openrouter" }));
    await userEvent.type(screen.getByLabelText("New API key"), "synthetic-d2-replacement");
    await userEvent.click(screen.getByRole("button", { name: "Save and verify" }));
    expect(await screen.findByText("ready")).toBeInTheDocument();
    expect(rotationBody).toEqual({ api_key: "synthetic-d2-replacement" });
    expect(calls.indexOf("POST /v1/model-connections/router1/rotate"))
      .toBeLessThan(calls.indexOf("POST /v1/model-connections/router1/verify"));
    expect(screen.queryByLabelText("New API key")).not.toBeInTheDocument();
  });

  it("validates the key client-side and never stores it in browser storage", async () => {
    let body = "";
    setup("/settings/models", {
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
      "GET /v1/model-connections": json(200, { items: [] }),
      "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai"] }),
      "POST /v1/model-connections": (init) => { body = init.body as string; return json(201, { id: "c2", provider: "fake", status: "ready", created_at: "" }); },
    });
    await screen.findByText("No model connections.");
    await userEvent.type(screen.getByLabelText("API key"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Add connection" }));
    expect(await screen.findByText("A key has at least 8 characters.")).toBeInTheDocument();
    expect(body).toBe("");
    await userEvent.clear(screen.getByLabelText("API key"));
    await userEvent.type(screen.getByLabelText("API key"), "sk-test-123456");
    // A provider is chosen from what the deployment serves; nothing is assumed on the reader's behalf.
    await screen.findByRole("option", { name: "openrouter" });
    await userEvent.selectOptions(screen.getByLabelText("Provider"), "openrouter");
    await userEvent.click(screen.getByRole("button", { name: "Add connection" }));
    await waitFor(() => expect(JSON.parse(body)).toEqual({ provider: "openrouter", api_key: "sk-test-123456" }));
    expect(JSON.stringify({ ...localStorage })).not.toContain("sk-test");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("sk-test");
    await waitFor(() => expect(screen.getByLabelText("API key")).toHaveValue(""));
  });
});

describe("session that ends behind an open screen", () => {
  it("returns to sign-in when an action is answered with 401", async () => {
    let sessionCalls = 0;
    const { router, calls } = setup("/home?new=1", {
      "GET /v1/projects": json(200, { items: [], next_cursor: null }),
      "GET /v1/session": () => { sessionCalls += 1; return sessionCalls === 1 ? SESSION.clone() : unauth.clone(); },
      "POST /v1/projects": unauth,
    });
    await userEvent.type(await screen.findByLabelText("Project name"), "Beta");
    await userEvent.click(screen.getByText("Create project", { selector: "button" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(calls.filter((c) => c === "GET /v1/session").length).toBeGreaterThan(1);
  });

  it("returns to sign-in when a screen's data is answered with 401", async () => {
    let sessionCalls = 0;
    const { router } = setup("/settings", {
      "GET /v1/session": () => { sessionCalls += 1; return sessionCalls === 1 ? SESSION.clone() : unauth.clone(); },
      "GET /v1/model-connections": unauth,
      "GET /v1/account/code-sharing": unauth,
    });
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  });

  it("does not loop when the session check itself is the 401", async () => {
    const { router, calls } = setup("/projects", { "GET /v1/session": unauth });
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(calls.filter((c) => c === "GET /v1/session")).toHaveLength(1);
  });
});

describe("sign out", () => {
  it("revokes the session, clears the cache and returns to the login page", async () => {
    const { router, queryClient, calls } = setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
      "POST /v1/logout": json(204, null),
    });
    await (await inMain()).findByRole("link", { name: /^Alpha\b/ });
    // Sign out lives in the account menu now, so the test opens it the way a person does.
    await userEvent.click(screen.getByRole("button", { name: "Account" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(calls).toContain("POST /v1/logout");
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
  });
});

describe("email and password sign-in", () => {
  const fill = async (email: string, pw: string, label = "Username or email") => {
    await userEvent.type(await screen.findByLabelText(label), email);
    await userEvent.type(screen.getByLabelText("Password"), pw);
  };

  it("signs in without a CSRF header, then opens Home", async () => {
    let init: RequestInit | null = null;
    const { router, calls } = setup("/login", {
      "POST /auth/login": (i) => { init = i; return json(204, null); },
      "GET /v1/projects": json(200, { items: [], next_cursor: null }),
    });
    await fill("ann@example.test", "correct horse battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/home"));
    expect((init as unknown as RequestInit).headers).not.toHaveProperty("X-CSRF-Token");
    expect(JSON.parse((init as unknown as RequestInit).body as string)).toEqual({ identifier: "ann@example.test", password: "correct horse battery" });
    expect((init as unknown as RequestInit).credentials).toBe("same-origin");
    await waitFor(() => expect(calls).toContain("GET /v1/projects"));
    expect(calls.indexOf("POST /auth/login")).toBeLessThan(calls.indexOf("GET /v1/projects"));
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("correct horse");
  });

  it("shows the generic server error and stays on the page when sign-in fails", async () => {
    const { router } = setup("/login", {
      "POST /auth/login": json(401, { code: "unauthenticated", message: "Email or password is incorrect, or the account is temporarily locked.", request_id: "r1" }),
    });
    await fill("ann@example.test", "wrong password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toContain("incorrect");
    expect(router.state.location.pathname).toBe("/login");
  });

  it("validates before any request is sent", async () => {
    const { calls } = setup("/login", {});
    await userEvent.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your username or email.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("registers, signs in and enforces the 12 character minimum on the client", async () => {
    const { router, calls } = setup("/login", {
      "POST /auth/register": json(201, { account_id: "a1" }),
      "POST /auth/login": json(204, null),
      "GET /v1/projects": json(200, { items: [], next_cursor: null }),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Create an account" }));
    await fill("new@example.test", "short", "Email");
    await userEvent.type(screen.getByLabelText("Username"), "new.dev");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("Use at least 12 characters.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
    await userEvent.clear(screen.getByLabelText("Password"));
    await userEvent.type(screen.getByLabelText("Password"), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/home"));
    // Registering signs the account in, so the next call is the session read rather than a sign-in.
    expect(calls.slice(0, 2)).toEqual(["POST /auth/register", "GET /v1/session"]);
  });

  it("requests a password reset and says a link was sent", async () => {
    setup("/login", { "POST /auth/password-reset/request": json(202, { status: "accepted" }) });
    await userEvent.click(await screen.findByRole("button", { name: "Forgot password" }));
    await userEvent.type(screen.getByLabelText("Email"), "ann@example.test");
    await userEvent.click(screen.getByRole("button", { name: "Reset password" }));
    const notice = (await screen.findByRole("status")).textContent ?? "";
    expect(notice).toContain("a reset link has been sent");
    expect(notice).not.toContain("not set up");
  });
});
