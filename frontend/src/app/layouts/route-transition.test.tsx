import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../modules/authentication/api";
import { AppProviders, createQueryClient } from "../providers/providers";
import { createTestRouter } from "../router/router.eager";
import { json } from "../../testing/http";

type Handler = (init: RequestInit) => Response;

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const handlers: Record<string, Handler | Response> = {
  "GET /v1/session": json(200, { account_id: "acc-1", csrf_token: "tok" }),
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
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

/**
 * jsdom has no View Transitions, so this covers the fallback every other browser gets: the page that arrives is the
 * page that animates. The timing lives in the stylesheet and is switched off under reduced motion there.
 */
describe("route transitions (B1)", () => {
  it("animates the page that arrives, not the one that leaves", async () => {
    setup();
    await screen.findByRole("heading", { name: "Alpha" });

    const first = document.querySelector(".tx-route-enter");
    expect(first).not.toBeNull();
    expect(first).toContainElement(screen.getByRole("heading", { name: "Alpha" }));

    // Another address is another page, and it enters the same way instead of appearing between two frames.
    const rail = within(document.querySelector("aside.tx-rail") as HTMLElement);
    await userEvent.setup().click(rail.getByRole("link", { name: "Home" }));
    await waitFor(() => expect(document.querySelector(".tx-route-enter")).not.toBe(first));
    expect(document.querySelector(".tx-route-enter")).toContainElement(await screen.findByRole("heading", { name: /^Welcome/ }));
  });

  it("moves the reader to the heading of the page that arrived", async () => {
    const { user } = setup();
    await screen.findByRole("heading", { name: "Alpha" });
    const rail = within(document.querySelector("aside.tx-rail") as HTMLElement);
    await user.click(rail.getByRole("link", { name: "Home" }));
    const heading = await screen.findByRole("heading", { name: /^Welcome/ });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });
});
