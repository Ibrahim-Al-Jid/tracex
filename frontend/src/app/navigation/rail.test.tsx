import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../modules/authentication/api";
import { AppProviders, createQueryClient } from "../providers/providers";
import { createTestRouter } from "../router/router.eager";
import { readRailCollapsed, writeRailCollapsed } from "./rail-state";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const handlers: Record<string, Handler | Response> = {
  "GET /v1/session": json(200, { account_id: "acc-1", csrf_token: "tok" }),
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
  "GET /v1/model-connections": json(200, { items: [] }),
};

function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = handlers[key.split("?")[0] ?? key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter("/projects/p1/overview")} /></AppProviders>);
  return { user: userEvent.setup() };
}

const rail = () => document.querySelector("aside.tx-rail");

describe("the rail (B1)", () => {
  beforeEach(() => window.localStorage.clear());

  it("keeps the reader's width on this device", () => {
    expect(readRailCollapsed()).toBe(false);
    writeRailCollapsed(true);
    expect(readRailCollapsed()).toBe(true);
    writeRailCollapsed(false);
    expect(readRailCollapsed()).toBe(false);
  });

  it("opens the width it was left at, and a collapsed rail still names every link", async () => {
    writeRailCollapsed(true);
    setup();

    await waitFor(() => expect(rail()).toHaveClass("w-16"));
    // 64px of icons: the marks stay, and each one keeps its name for a screen reader and for a pointer.
    expect(await screen.findByRole("link", { name: "Home" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add project" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Account" })).toBeInTheDocument();
    // The recent projects list is not in the rail: a list of truncated names in 64px is a list of guesses.
    expect(screen.getByRole("link", { name: "Projects" })).toHaveAttribute("href", "/home/projects");
    expect(screen.getByRole("link", { name: "Models" })).toHaveAttribute("href", "/models");
    expect(screen.queryByRole("heading", { name: "Recent projects" })).toBeNull();
  });

  it("expands from the rail and remembers it", async () => {
    writeRailCollapsed(true);
    const { user } = setup();

    await user.click(await screen.findByRole("button", { name: "Expand navigation" }));

    await waitFor(() => expect(rail()).toHaveClass("w-60"));
    expect(window.localStorage.getItem("tracex.rail.collapsed")).toBe("false");
    expect(screen.getByRole("heading", { name: "Recent projects" })).toBeInTheDocument();
  });
});
