import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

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
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter(path)} /></AppProviders>);
  return f;
}

describe("workspace Home", () => {
  it("uses the username in the welcome when the profile name is an email and links to recent projects", async () => {
    setup("/projects", {
      "GET /v1/account": json(200, { id: "acc-1", name: "rana@example.test", email: "rana@example.test", username: "rana.dev" }),
      "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
    });
    const main = within(await screen.findByRole("main"));
    expect(await main.findByRole("heading", { name: "Welcome, rana.dev" })).toBeInTheDocument();
    expect(main.queryByText("rana@example.test")).toBeNull();
    expect(await main.findByRole("link", { name: /^Alpha\b/ })).toHaveAttribute("href", "/projects/p1/overview");
    expect(main.queryByText("p1")).toBeNull();
  });

  it.each([
    [/Scan source code/, "Source code"], [/GitHub repository/, "GitHub repositories"],
  ])("opens the matching input from the %s card", async (card, input) => {
    setup("/home", { "GET /v1/projects": json(200, { items: [], next_cursor: null }) });
    const main = within(await screen.findByRole("main"));
    expect(screen.queryByLabelText("Project name")).toBeNull();
    await userEvent.click(await main.findByRole("link", { name: card }));
    expect(await screen.findByLabelText("Project name")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: input })).toBeChecked();
    await userEvent.click(screen.getByText("Cancel", { selector: "button" }));
    await waitFor(() => expect(screen.queryByLabelText("Project name")).toBeNull());
  });
});
