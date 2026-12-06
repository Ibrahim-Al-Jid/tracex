import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = (scanId: string, state: string) => ({ scan_id: scanId, state, message: "The review finished.", ended_at: null });
const finding = (findingId: string, over: Record<string, unknown> = {}) => ({
  finding_id: findingId,
  occurrence_id: `o-${findingId}`,
  weakness_id: "WK-014",
  validation_state: "needs_review",
  observation_state: "observed",
  severity: "high",
  priority: "P1",
  confidence: "medium",
  score: 62.5,
  evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
  ...over,
});

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    // A paged request carries its cursor in the query, so a handler is keyed by the path without it.
    const path = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[path]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls, router };
}

/** The shell every findings screen needs: the project it belongs to and its reviews. */
const shell = (reviews: unknown[]): Record<string, Handler | Response> => ({
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: reviews, next_cursor: null }),
});

describe("findings list", () => {
  it("reads the newest finished review and lists its findings", async () => {
    const { calls } = setup("/projects/p1/findings", {
      // The API pages a project's reviews oldest first, so the running review here is the newer one.
      ...shell([scan("s1", "completed"), scan("s2", "running")]),
      "GET /v1/projects/p1/scans/s1/findings": json(200, {
        items: [finding("f1"), finding("f2", { weakness_id: "WK-001", validation_state: "validated", priority: "P2" })],
        next_cursor: null,
        scan_state: "completed",
      }),
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByText("WK-014")).toBeInTheDocument();
    expect(main.getByText("WK-001")).toBeInTheDocument();
    // The row leads with the rule's own name; the registry code stays, as secondary text.
    expect(main.getByRole("link", { name: "Session cookie without the HttpOnly attribute" })).toBeInTheDocument();
    expect(main.getByRole("link", { name: "Session cookie without the Secure attribute" })).toBeInTheDocument();
    // And it says where the check looked, in the words the evidence screens use.
    expect(main.getAllByText("server.js, line 6").length).toBe(2);
    expect(main.getByText(/Review s1 · 2 findings/)).toBeInTheDocument();
    expect(calls).toContain("GET /v1/projects/p1/scans/s1/findings");
  });

  it("picks the newer of two finished reviews, not the one the API answers first", async () => {
    const { calls } = setup("/projects/p1/findings", {
      ...shell([scan("s1", "completed"), scan("s2", "partial")]),
      "GET /v1/projects/p1/scans/s1/findings": json(200, { items: [finding("f1")], next_cursor: null, scan_state: "completed" }),
      "GET /v1/projects/p1/scans/s2/findings": json(200, { items: [], next_cursor: null, scan_state: "partial" }),
    });

    // Both reviews have finished, so the newest is the one to read; the API listed it last.
    expect(await screen.findByLabelText("Review")).toHaveValue("s2");
    await waitFor(() => expect(calls).toContain("GET /v1/projects/p1/scans/s2/findings"));
    expect(calls).not.toContain("GET /v1/projects/p1/scans/s1/findings");
  });

  it("asks for the next page with the cursor the first one answered", async () => {
    let page = 0;
    const { calls } = setup("/projects/p1/findings", {
      ...shell([scan("s1", "completed")]),
      "GET /v1/projects/p1/scans/s1/findings": () => {
        page += 1;
        return page === 1
          ? json(200, { items: [finding("f1")], next_cursor: "cur-2", scan_state: "completed" })
          : json(200, { items: [finding("f2", { weakness_id: "WK-016" })], next_cursor: null, scan_state: "completed" });
      },
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByText("WK-014")).toBeInTheDocument();
    // One page is in and the API sends no total, so the count says what it is: what is loaded so far.
    expect(main.getByText("Review s1 · 1 finding so far")).toBeInTheDocument();
    await userEvent.click(main.getByRole("button", { name: "Load more findings" }));

    expect(await main.findByText("WK-016")).toBeInTheDocument();
    expect(await main.findByText("Review s1 · 2 findings")).toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/findings?cursor=cur-2"))).toHaveLength(1);
    await waitFor(() => expect(main.queryByRole("button", { name: "Load more findings" })).not.toBeInTheDocument());
  });

  it("narrows the list to the findings that still need a decision", async () => {
    setup("/projects/p1/findings", {
      ...shell([scan("s1", "completed")]),
      "GET /v1/projects/p1/scans/s1/findings": json(200, {
        items: [finding("f1"), finding("f2", { weakness_id: "WK-001", validation_state: "validated" })],
        next_cursor: null,
        scan_state: "completed",
      }),
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByText("WK-014")).toBeInTheDocument();
    await userEvent.selectOptions(main.getByLabelText("Show"), "needs_review");

    expect(main.getByText("WK-014")).toBeInTheDocument();
    expect(main.queryByText("WK-001")).not.toBeInTheDocument();
    expect(main.getByText(/filter covers the findings loaded so far/)).toBeInTheDocument();
  });

  it("switches to another review and says so in the address", async () => {
    const { router, calls } = setup("/projects/p1/findings", {
      ...shell([scan("s0", "partial"), scan("s1", "completed")]),
      "GET /v1/projects/p1/scans/s1/findings": json(200, { items: [finding("f1")], next_cursor: null, scan_state: "completed" }),
      "GET /v1/projects/p1/scans/s0/findings": json(200, { items: [finding("f9", { weakness_id: "WK-019" })], next_cursor: null, scan_state: "partial" }),
    });

    const main = within(await screen.findByRole("main"));
    await main.findByText("WK-014");
    await userEvent.selectOptions(main.getByLabelText("Review"), "s0");

    expect(await main.findByText("WK-019")).toBeInTheDocument();
    expect(router.state.location.search).toBe("?review=s0");
    expect(calls).toContain("GET /v1/projects/p1/scans/s0/findings");
  });

  it("says a running review has nothing to show yet", async () => {
    setup("/projects/p1/findings", {
      ...shell([scan("s2", "running")]),
      "GET /v1/projects/p1/scans/s2/findings": json(200, { items: [], next_cursor: null, scan_state: "running" }),
    });
    expect(await screen.findByText(/This review is still running/)).toBeInTheDocument();
  });

  it("says a finished review found nothing", async () => {
    setup("/projects/p1/findings", {
      ...shell([scan("s1", "completed")]),
      "GET /v1/projects/p1/scans/s1/findings": json(200, { items: [], next_cursor: null, scan_state: "completed" }),
    });
    expect(await screen.findByText("This review has no findings.")).toBeInTheDocument();
  });

  it("says a project has no reviews and points at the overview", async () => {
    setup("/projects/p1/findings", shell([]));
    expect(await screen.findByText("This project has no reviews yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the project overview" })).toHaveAttribute("href", "/projects/p1/overview");
  });

  it("shows the failure and offers a retry", async () => {
    setup("/projects/p1/findings", {
      ...shell([scan("s1", "completed")]),
      "GET /v1/projects/p1/scans/s1/findings": json(500, { code: "internal_error", message: "The findings could not be read.", request_id: "r9" }),
    });
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The findings could not be read.");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
