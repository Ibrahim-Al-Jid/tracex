import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  disposition: null,
};
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 1, skipped: 0 }, records: [] },
  not_applicable: [],
  findings: [],
};

const DECISION = "PUT /v1/projects/p1/findings/f1/disposition";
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
    if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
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

async function ready() {
  const main = within(await screen.findByRole("main"));
  await main.findByRole("button", { name: "Save decision" });
  return main;
}

describe("a finding's decision", () => {
  it("stays open and unsent until a decision and a reason are both there", async () => {
    const { calls } = setup(shell);
    const main = await ready();
    // Nobody has decided, and the panel says so rather than showing an empty table of a decision nobody made.
    expect(main.getByText("Nobody has decided about this finding yet, so it is open.")).toBeInTheDocument();

    const save = main.getByRole("button", { name: "Save decision" });
    expect(save).toBeDisabled();
    fireEvent.change(main.getByLabelText("Set the decision to"), { target: { value: "false_positive" } });
    expect(save).toBeDisabled();
    fireEvent.change(main.getByLabelText("Why this decision"), { target: { value: "no" } });
    // The contract's own floor is three characters, so the button says so before the API has to.
    expect(save).toBeDisabled();
    fireEvent.click(save);
    await new Promise((r) => setTimeout(r, 0));
    expect(calls.some((c) => c.key === DECISION)).toBe(false);
  });

  it("sends the state and the reason, and no expiry for a decision that has none", async () => {
    const { calls } = setup({ ...shell, [DECISION]: json(200, { state: "false_positive", reason: "test fixture", expires_at: null, cause: "owner", at: "2026-12-12T09:00:00Z" }) });
    const main = await ready();
    fireEvent.change(main.getByLabelText("Set the decision to"), { target: { value: "false_positive" } });
    fireEvent.change(main.getByLabelText("Why this decision"), { target: { value: "the cookie is set by the framework" } });
    fireEvent.click(main.getByRole("button", { name: "Save decision" }));

    await waitFor(() => expect(calls.some((c) => c.key === DECISION)).toBe(true));
    const sent = calls.find((c) => c.key === DECISION);
    if (sent === undefined) throw new Error("the decision was not sent");
    expect(JSON.parse(String(sent.init.body))).toEqual({
      state: "false_positive",
      reason: "the cookie is set by the framework",
      expires_at: null,
    });
  });

  it("offers an expiry for an accepted risk only, and sends it", async () => {
    const { calls } = setup({ ...shell, [DECISION]: json(200, { state: "accepted_risk", reason: "known and accepted", expires_at: "2027-01-31T00:00:00Z", cause: "owner", at: "2026-12-12T09:00:00Z" }) });
    const main = await ready();
    expect(main.queryByLabelText("Accepted until")).toBeNull();

    fireEvent.change(main.getByLabelText("Set the decision to"), { target: { value: "accepted_risk" } });
    fireEvent.change(main.getByLabelText("Why this decision"), { target: { value: "known and accepted until the rewrite" } });
    fireEvent.change(main.getByLabelText("Accepted until"), { target: { value: "2027-01-31" } });
    fireEvent.click(main.getByRole("button", { name: "Save decision" }));

    await waitFor(() => expect(calls.some((c) => c.key === DECISION)).toBe(true));
    const sent = calls.find((c) => c.key === DECISION);
    if (sent === undefined) throw new Error("the decision was not sent");
    const body = JSON.parse(String(sent.init.body)) as { state: string; expires_at: string | null };
    expect(body.state).toBe("accepted_risk");
    // The chosen day is the last day the risk is accepted, so the cutoff is its end in UTC, not its first instant.
    // The end of the day the person picked, in their own timezone: the runner's here, so the expectation is built the
    // same way the control builds it rather than assuming the suite runs in UTC.
    expect(body.expires_at).toBe(new Date("2027-01-31T23:59:59.999").toISOString());
  });

  it("shows the decision in force, with its reason and its cause", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, {
        ...finding,
        disposition: { state: "accepted_risk", reason: "the framework sets this cookie", expires_at: "2027-01-31T00:00:00Z", cause: "owner", at: "2026-12-12T09:00:00Z" },
      }),
    });
    const main = await ready();
    // The badge in the header and the panel both say it, which is the point: one state, printed where a reader looks.
    expect(main.getAllByText("Accepted risk").length).toBeGreaterThanOrEqual(1);
    expect(main.getByText("the framework sets this cookie")).toBeInTheDocument();
    // The expiry is shown, because an accepted risk is the one decision that stops applying on a date.
    expect(main.getByText(/2027/)).toBeInTheDocument();
  });

  it("reads an expired accepted risk as open, because that is what the API answers", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, {
        ...finding,
        disposition: { state: "open", reason: "the framework sets this cookie", expires_at: "2026-12-01T00:00:00Z", cause: "owner", at: "2026-11-01T09:00:00Z" },
      }),
    });
    const main = await ready();
    // The row written was an accepted risk; the decision in force is open, and the screen says what the API says.
    expect(main.getAllByText("Open").length).toBeGreaterThanOrEqual(1);
    // The option in the select is a choice, not a claim about this finding: only a badge would be one.
    expect(main.queryAllByText("Accepted risk").filter((el) => el.tagName === "SPAN")).toEqual([]);
  });
});
