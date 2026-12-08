import { QueryClient } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

/** The review's status is asked for and never answered, which is the state the page shows while it loads. */
function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`.split("?")[0] ?? "";
    if (key === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
    if (key === "GET /v1/projects") return json(200, { items: [project], next_cursor: null });
    if (key === "GET /v1/projects/p1") return json(200, project);
    if (key === "GET /v1/projects/p1/scans") return json(200, { items: [], next_cursor: null });
    if (key === "GET /v1/projects/p1/scans/s2/status") return new Promise<Response>(() => {});
    throw new Error(`unexpected request ${key}`);
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter("/projects/p1/scans/s2")} /></AppProviders>);
}

describe("the review screen while it loads", () => {
  it("shows the page's own shape instead of the word Loading", async () => {
    setup();

    // The announcement stays for a screen reader; the visible page is the shape of what is coming.
    const status = await screen.findByText("Loading this review…");
    expect(status).toHaveAttribute("role", "status");
    expect(document.querySelector("[aria-busy='true']")).not.toBeNull();
    expect(screen.queryByText("Loading…")).toBeNull();
  });
});
