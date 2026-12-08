import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

type Handler = (init: RequestInit) => Response | Promise<Response>;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null };
const finding = {
  finding_id: "f1",
  occurrence_id: "o1",
  weakness_id: "WK-014",
  validation_state: "needs_review",
  observation_state: "observed",
  severity: "high",
  priority: "P1",
  confidence: "medium",
  score: 62.5,
  evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
};
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 1, skipped: 0 }, records: [] },
  not_applicable: [],
  findings: [],
};

const OVERRIDE = "PUT /v1/projects/p1/findings/f1/override";
const shell: Record<string, Handler | Response> = {
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
  "GET /v1/projects/p1/scans/s1/report": json(200, report),
  "GET /v1/projects/p1/scans/s1/findings/f1": json(200, finding),
};

function setup(handlers: Record<string, Handler | Response>) {
  const calls: { key: string; init: RequestInit }[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push({ key, init });
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? await h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter("/projects/p1/findings/f1?review=s1")} />
    </AppProviders>,
  );
  return { calls };
}

/** The priority badge in the header, which is the span with the text, not the matching option in the select. */
function badge(main: ReturnType<typeof within>, text: string) {
  return main.queryAllByText(text).filter((el: Element) => el.tagName === "SPAN");
}

/** The screen the finding's own answer draws: the priority control is only there once the finding has loaded. */
async function ready() {
  const main = within(await screen.findByRole("main"));
  await main.findByRole("button", { name: "Save priority" });
  return main;
}

function fill(main: ReturnType<typeof within>, choice: string, reason: string) {
  fireEvent.change(main.getByLabelText("Set the priority to"), { target: { value: choice } });
  fireEvent.change(main.getByLabelText("Why"), { target: { value: reason } });
}

describe("priority override", () => {
  it("keeps Save off until a reason is written, and sends nothing before then", async () => {
    const { calls } = setup(shell);
    const main = await ready();
    const save = main.getByRole("button", { name: "Save priority" });
    expect(save).toBeDisabled();

    fireEvent.change(main.getByLabelText("Set the priority to"), { target: { value: "P0" } });
    expect(save).toBeDisabled();
    fireEvent.click(save);
    fireEvent.change(main.getByLabelText("Why"), { target: { value: "   " } });
    expect(save).toBeDisabled();
    fireEvent.click(save);
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.some((c) => c.key === OVERRIDE)).toBe(false);
  });

  it("shows the new priority before the server answers, then says what changed", async () => {
    let release!: (r: Response) => void;
    const gate = new Promise<Response>((r) => {
      release = r;
    });
    setup({ ...shell, [OVERRIDE]: () => gate });
    const main = await ready();
    expect(badge(main, "P1")).toHaveLength(1);

    fill(main, "P0", "This one is live on the login route.");
    fireEvent.click(main.getByRole("button", { name: "Save priority" }));
    // The header moves to the chosen priority while the request is still open.
    await waitFor(() => expect(badge(main, "P0")).toHaveLength(1));

    release(json(200, { applies_from: "2026-12-07T00:00:00Z", finding_id: "f1", priority: "P0", reason: "live" }));
    expect(await screen.findByText("The finding's priority is now P0.")).toBeInTheDocument();
    // And it stays there: nothing re-reads the finding and puts the old priority back over it.
    expect(badge(main, "P0")).toHaveLength(1);
    expect(badge(main, "P1")).toHaveLength(0);
  });

  it("puts the priority back and says why when the server refuses it", async () => {
    setup({ ...shell, [OVERRIDE]: json(422, { code: "validation_error", message: "The reason is too short to record." }) });
    const main = await ready();
    expect(badge(main, "P1")).toHaveLength(1);

    fill(main, "P0", "no");
    fireEvent.click(main.getByRole("button", { name: "Save priority" }));
    expect(await main.findByRole("alert")).toBeInTheDocument();
    await waitFor(() => expect(badge(main, "P0")).toHaveLength(0));
    expect(badge(main, "P1")).toHaveLength(1);
    // Nothing claims the change happened.
    expect(screen.queryByText("The finding's priority is now P0.")).toBeNull();
  });

  it("undoes with the priority it replaced, a reason, and a key of its own", async () => {
    const { calls } = setup({
      ...shell,
      [OVERRIDE]: (init: RequestInit) => {
        const body = JSON.parse(String(init.body)) as { priority: string | null; reason: string };
        return json(200, { applies_from: "2026-12-07T00:00:00Z", finding_id: "f1", priority: body.priority, reason: body.reason });
      },
    });
    const main = await ready();
    fill(main, "P0", "This one is live on the login route.");
    fireEvent.click(main.getByRole("button", { name: "Save priority" }));
    expect(await screen.findByText("The finding's priority is now P0.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(calls.filter((c) => c.key === OVERRIDE)).toHaveLength(2));

    const [first, second] = calls.filter((c) => c.key === OVERRIDE);
    if (first === undefined || second === undefined) throw new Error("the override was not sent twice");
    const undoBody = JSON.parse(String(second.init.body)) as { priority: string | null; reason: string };
    // Undo puts back what the finding had, which was the review's own P1.
    expect(undoBody.priority).toBe("P1");
    expect(undoBody.reason.trim()).not.toBe("");
    // Every mutation carries a key, and the undo is a new request rather than a replay of the first.
    const key = (init: RequestInit) => (init.headers as Record<string, string>)["Idempotency-Key"] ?? "";
    expect(key(first.init).length).toBeGreaterThanOrEqual(8);
    expect(key(second.init)).not.toBe(key(first.init));
  });

  it("offers no accept, reject or needs-review controls", async () => {
    setup(shell);
    const main = await ready();
    for (const name of ["Accept", "Reject", "Needs review"]) {
      expect(main.queryByRole("button", { name })).toBeNull();
    }
  });
});
