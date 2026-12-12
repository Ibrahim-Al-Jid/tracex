import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

type Handler = (init: RequestInit) => Response | Promise<Response>;
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };
const finished = {
  scan_id: "s1", state: "completed", message: "The review finished.", partial: false,
  started_at: "2026-12-03T10:00:00Z", ended_at: "2026-12-03T10:05:00Z", failure: null, report_available: true,
  agents: [], stages: [],
};

function setup(handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    // A document read sends no method, which is a GET.
    const key = `${init.method ?? "GET"} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && handlers[key] === undefined ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects/p1/scans/s1")} />
    </AppProviders>,
  );
  return { calls };
}

const shell: Record<string, Handler | Response> = {
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans/s1/status": json(200, finished),
};

const OUTPUT = "GET /v1/projects/p1/scans/s1/tools/tr-1/output";

describe("a review's tool runs", () => {
  it("names the tool, its version, its state and whether the output is still kept", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/scans/s1/tools": json(200, {
        items: [
          { tool_run_id: "tr-1", tool_id: "semgrep", tool_version: "1.99.0", state: "completed", raw_available: true, created_at: "2026-12-03T10:01:00Z" },
        ],
      }),
    });
    const tools = within(await screen.findByRole("region", { name: "Tools" }));
    expect(await tools.findByText("semgrep")).toBeInTheDocument();
    expect(tools.getByText("1.99.0")).toBeInTheDocument();
    expect(tools.getByText("completed")).toBeInTheDocument();
    expect(await tools.findByRole("button", { name: "Show the output" })).toBeInTheDocument();
  });

  it("says the output is gone instead of asking for bytes the API no longer has", async () => {
    const { calls } = setup({
      ...shell,
      "GET /v1/projects/p1/scans/s1/tools": json(200, {
        items: [
          { tool_run_id: "tr-2", tool_id: "osv-scanner", tool_version: "2.7.1", state: "completed", raw_available: false, created_at: "2026-12-03T10:01:00Z" },
        ],
      }),
    });
    const tools = within(await screen.findByRole("region", { name: "Tools" }));
    expect(await tools.findByText("No raw output is kept for this run.")).toBeInTheDocument();
    // The output route is never asked for when the list says it is not kept. Every /output call is counted, not just the
    // one this test happens to name.
    expect(tools.queryByRole("button", { name: "Show the output" })).toBeNull();
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.filter((c) => c.includes("/output"))).toEqual([]);
  });

  it("reads the output only when a reader opens it, and shows it as text", async () => {
    const { calls } = setup({
      ...shell,
      "GET /v1/projects/p1/scans/s1/tools": json(200, {
        items: [
          { tool_run_id: "tr-1", tool_id: "semgrep", tool_version: "1.99.0", state: "completed", raw_available: true, created_at: "2026-12-03T10:01:00Z" },
        ],
      }),
      [OUTPUT]: () => new Response("<script>alert(1)</script>\nfindings: 0\n", { status: 200, headers: { "Content-Type": "text/plain" } }),
    });
    const tools = within(await screen.findByRole("region", { name: "Tools" }));
    await new Promise((r) => setTimeout(r, 0));
    // Nothing is fetched until the reader asks for it.
    expect(calls.filter((c) => c.includes("/output"))).toEqual([]);

    await userEvent.click(await tools.findByRole("button", { name: "Show the output" }));
    // The exact run that was opened is the one asked for, and only it.
    await waitFor(() => expect(calls.filter((c) => c.includes("/output"))).toEqual([OUTPUT]));
    const pre = await tools.findByText(/findings: 0/);
    // The bytes are text, not markup: what looks like a script tag stays a string in a <pre>.
    expect(pre.tagName).toBe("PRE");
    expect(pre.textContent).toContain("<script>alert(1)</script>");
    expect(pre.querySelector("script")).toBeNull();
  });

  it("reads the list exactly once more when the run finishes, and shows it when the answer arrives", async () => {
    // The status poll and the tools read are separate requests. While the review runs the list is empty and says so; when
    // it finishes the list must be read again - once, not in a loop - or a review that ran tools reports that none did.
    let statusCalls = 0;
    let toolsCalls = 0;
    let release!: (r: Response) => void;
    const closing = new Promise<Response>((resolve) => {
      release = resolve;
    });
    setup({
      ...shell,
      "GET /v1/projects/p1/scans/s1/status": () => {
        statusCalls += 1;
        return statusCalls === 1
          ? json(200, { ...finished, state: "running", ended_at: null, report_available: false })
          : json(200, finished);
      },
      "GET /v1/projects/p1/scans/s1/tools": () => {
        toolsCalls += 1;
        if (toolsCalls === 1) return json(200, { items: [] });
        // Every read after the first is held open, so a loop would show up as a second held request.
        return closing;
      },
    });
    const tools = within(await screen.findByRole("region", { name: "Tools" }));
    expect(await tools.findByText("No tool has run yet.")).toBeInTheDocument();

    // The run turns terminal: the closing read starts, and the stale empty answer is not printed as final while it runs.
    await waitFor(() => expect(toolsCalls).toBe(2), { timeout: 6000 });
    expect(tools.getByText("Reading the tools…")).toBeInTheDocument();
    expect(tools.queryByText("No tool ran in this review.")).toBeNull();

    // One request, not a loop: nothing else is started while the closing answer is outstanding.
    await new Promise((r) => setTimeout(r, 500));
    expect(toolsCalls).toBe(2);

    release(json(200, {
      items: [{ tool_run_id: "tr-1", tool_id: "semgrep", tool_version: "1.99.0", state: "completed", raw_available: true, created_at: "2026-12-03T10:01:00Z" }],
    }));
    expect(await tools.findByText("semgrep")).toBeInTheDocument();
    expect(toolsCalls).toBe(2);
  });

  it("says no tool ran rather than showing an empty table", async () => {
    setup({ ...shell, "GET /v1/projects/p1/scans/s1/tools": json(200, { items: [] }) });
    const tools = within(await screen.findByRole("region", { name: "Tools" }));
    expect(await tools.findByText("No tool ran in this review.")).toBeInTheDocument();
  });
});
