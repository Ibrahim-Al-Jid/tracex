import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

type Handler = (init: RequestInit) => Response | Promise<Response>;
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
    // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
    // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
    if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (h === undefined && /^GET .*\/tools$/.test(key)) return json(200, { items: [] });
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
  fireEvent.change(main.getByLabelText("Why this priority"), { target: { value: reason } });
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
    fireEvent.change(main.getByLabelText("Why this priority"), { target: { value: "   " } });
    expect(save).toBeDisabled();
    fireEvent.click(save);
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.some((c) => c.key === OVERRIDE)).toBe(false);
  });

  it("keeps the review's priority as stored and shows the person's priority beside it, from the next review", async () => {
    let release!: (r: Response) => void;
    const gate = new Promise<Response>((r) => {
      release = r;
    });
    setup({ ...shell, [OVERRIDE]: () => gate });
    const main = await ready();
    expect(badge(main, "P1")).toHaveLength(1);

    fill(main, "P0", "This one is live on the login route.");
    fireEvent.click(main.getByRole("button", { name: "Save priority" }));
    // Nothing is painted while the request is open: this review recorded P1, and an override does not edit that.
    await new Promise((r) => setTimeout(r, 0));
    expect(badge(main, "P1")).toHaveLength(1);
    expect(badge(main, "P0")).toHaveLength(0);

    release(json(200, { applies_from: "next_scan", finding_id: "f1", priority: "P0", reason: "live" }));
    expect(await screen.findByTestId("your-priority")).toHaveTextContent("Your priority: P0, from the next review.");
    // The review's own priority is what the page still prints in the finding's own place.
    expect(badge(main, "P1")).toHaveLength(1);
    expect(badge(main, "P0")).toHaveLength(0);
  });

  it("says why when the server refuses it, and claims nothing happened", async () => {
    setup({ ...shell, [OVERRIDE]: json(422, { code: "validation_error", message: "The reason is too short to record." }) });
    const main = await ready();
    expect(badge(main, "P1")).toHaveLength(1);

    fill(main, "P0", "no");
    fireEvent.click(main.getByRole("button", { name: "Save priority" }));
    expect(await main.findByRole("alert")).toHaveTextContent("The reason is too short to record.");
    expect(badge(main, "P1")).toHaveLength(1);
    // Nothing claims the change happened.
    expect(screen.queryByTestId("your-priority")).toBeNull();
  });

  it("offers no undo, because the previous override is not readable from here", async () => {
    // An undo would have put back the report's own historical priority and called that a reversal, creating an override
    // where there was none. The panel says what the server answered and leaves a change of mind to a second decision.
    setup({
      ...shell,
      [OVERRIDE]: json(200, { applies_from: "next_scan", finding_id: "f1", priority: "P0", reason: "live" }),
    });
    const main = await ready();
    fill(main, "P0", "This one is live on the login route.");
    fireEvent.click(main.getByRole("button", { name: "Save priority" }));
    expect(await screen.findByTestId("your-priority")).toHaveTextContent("Your priority: P0, from the next review.");
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
    // And the line says where it came from, because a reload does not read the override back.
    expect(screen.getByTestId("your-priority")).toHaveTextContent("reloading the page does not read the override back");
  });

  it("offers no accept, reject or needs-review controls", async () => {
    setup(shell);
    const main = await ready();
    for (const name of ["Accept", "Reject", "Needs review"]) {
      expect(main.queryByRole("button", { name })).toBeNull();
    }
  });
});
