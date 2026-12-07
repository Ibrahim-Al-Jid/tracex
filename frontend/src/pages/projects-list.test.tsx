import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../api/client";
import { AppProviders, createQueryClient } from "../app/providers";
import { createTestRouter } from "../app/router.eager";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter(path)} /></AppProviders>);
  return f;
}

describe("project list", () => {
  it("names each project, when it was created and its state, without printing its id", async () => {
    setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    });

    // The rail lists recent projects too, so the card is the link inside the page itself.
    const main = await screen.findByRole("main");
    const link = await within(main).findByRole("link", { name: "Alpha" });
    const card = link.closest("li");
    expect(card).not.toBeNull();
    expect(within(card as HTMLElement).getByText(/Created/)).toBeInTheDocument();
    // The id is in the address the card opens, not on the card: a UUID on a card is not a name.
    expect(within(card as HTMLElement).queryByText("p1")).toBeNull();
  });

  it("offers one action to name a project, and opens the form when it is asked for", async () => {
    setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    });

    const action = await screen.findByRole("button", { name: "Create a project" });
    // Beside a list of projects the form is not sitting open: the list is the destination.
    expect(screen.queryByLabelText("Project name")).toBeNull();
    await userEvent.click(action);
    expect(await screen.findByLabelText("Project name")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByLabelText("Project name")).toBeNull());
  });

  it("has the form open when there is nothing else to do", async () => {
    setup("/projects", {
      "GET /v1/projects": json(200, { items: [], next_cursor: null }),
    });

    expect(await screen.findByLabelText("Project name")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create a project" })).toBeNull();
  });

  it("does not label the product with an internal milestone", async () => {
    setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    });

    await screen.findAllByRole("link", { name: "Alpha" });
    expect(screen.queryByText(/Phase 1/)).toBeNull();
  });
});

describe("pointing at a project", () => {
  it("fetches that project's own data on intent, and fetches nothing while the list just sits there", async () => {
    const f = setup("/projects", {
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
      "GET /v1/projects/p1": json(200, project),
    });
    const asked = () => f.mock.calls.some(([url]) => String(url).includes("/v1/projects/p1"));

    // The rail names the same project, so the row is picked out by its own list item.
    const link = (await screen.findAllByRole("link", { name: "Alpha" })).find((el) => el.closest("li.tx-project-row") !== null);
    expect(link).toBeDefined();
    expect(asked()).toBe(false);

    await userEvent.hover(link!);
    await waitFor(() => expect(asked()).toBe(true));
  });
});
