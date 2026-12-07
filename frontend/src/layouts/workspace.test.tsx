import { QueryClient } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../api/client";
import { AppProviders, createQueryClient } from "../app/providers";
import { createTestRouter } from "../app/router";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s2", state: "completed", message: "The review finished.", ended_at: "2026-12-02T09:00:00Z" };
const handlers: Record<string, Handler | Response> = {
  "GET /v1/session": json(200, { account_id: "acc-1", csrf_token: "tok" }),
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
  "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
  "GET /v1/model-connections": json(200, { items: [] }),
  "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
};

function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = handlers[key.split("?")[0] ?? key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter("/projects/p1/overview")} /></AppProviders>);
}

/**
 * jsdom has no layout, so what this can prove is the document order both shapes rely on: the page comes first, its
 * facts second, and the facts are a named region. Where they sit is the stylesheet's, and the browser suite measures it.
 */
describe("the workspace (B1)", () => {
  it("puts the page before its facts, and the facts in a named region", async () => {
    setup();

    const rail = await screen.findByRole("complementary", { name: "Project context" });
    expect(within(rail).getByRole("heading", { name: "Latest review" })).toBeInTheDocument();
    // The rail names the latest review and its state once; the history is the Reviews section's job, so the rail does
    // not repeat the table here.
    expect(within(rail).queryByRole("table")).toBeNull();
    expect(within(rail).getByText(/Finished 02 Dec 2026/)).toBeInTheDocument();
    expect(within(rail).getByRole("link", { name: "Open review s2" })).toBeInTheDocument();

    const main = document.querySelector(".tx-workspace-main");
    expect(main).not.toBeNull();
    // The page's own work stays in the main column; only the facts beside it moved.
    const panel = within(main as HTMLElement).getByRole("region", { name: "Upload and start a review" });
    // Uploading and starting are one job, so they are one panel, in that order.
    expect(within(panel).getByRole("heading", { name: "1. Upload source" })).toBeInTheDocument();
    expect(within(panel).getByRole("heading", { name: "2. Start the review" })).toBeInTheDocument();
    expect(within(panel).getByLabelText("Source archive")).toBeInTheDocument();
    expect(within(main as HTMLElement).queryByRole("heading", { name: "Latest review" })).toBeNull();
    expect((main as HTMLElement).compareDocumentPosition(rail) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // Declarations rank findings; they do not start a review, so they sit under it, closed.
    const declarations = (main as HTMLElement).querySelector("details");
    expect(declarations).not.toBeNull();
    expect(declarations?.open).toBe(false);
    expect(declarations?.querySelector("summary")?.textContent).toContain("Asset exposure and criticality");
  });
});
