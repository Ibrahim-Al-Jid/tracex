// The decision column reads from the findings route, and that read has three states. Two of them are not "nobody has
// decided": a read still in flight and a read that failed. Printing "Open" in either case would show an accepted risk or
// a fixed finding as open, which is a claim the API never made.
import { render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

type Handler = (init: RequestInit) => Response | Promise<Response>;
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null };
const finding = {
  finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-014", validation_state: "needs_review",
  locator: { path: "server.js", start_line: 6, end_line: 6 }, evidence_digest: "c".repeat(64), merged_observations: 1,
  severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1", needs_review: false, lifecycle: "new",
  suggested_resolution: null, evidence: [],
};
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 1, skipped: 0 }, records: [] }, not_applicable: [], findings: [finding],
};

function setup(decisions: Handler | Response) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method ?? "GET"} ${url}`;
    const handlers: Record<string, Handler | Response> = {
      "GET /v1/session": json(200, { account_id: "acc-1", csrf_token: "tok" }),
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      "GET /v1/projects/p1/scans/s1/findings": decisions,
    };
    const h = handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? await h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects/p1/reviews/s1")} />
    </AppProviders>,
  );
}

async function cell() {
  const table = await screen.findByRole("table", { name: "Findings" });
  return within(table).getByTestId("decision-f1");
}

describe("the decision column", () => {
  it("says it is still checking rather than guessing Open", async () => {
    // A read that never answers: the cell must not claim a state it has not been told.
    setup(() => new Promise<Response>(() => {}));
    const td = await cell();
    expect(td).toHaveTextContent("Checking…");
    expect(td).not.toHaveTextContent("Open");
  });

  it("says the decisions are not available when the read failed", async () => {
    setup(json(500, { code: "internal_error", message: "The findings could not be read." }));
    const td = await cell();
    expect(await within(td).findByText("Not available")).toBeInTheDocument();
    expect(td).not.toHaveTextContent("Open");
  });

  it("shows Open when the API answered with an explicit null decision", async () => {
    setup(json(200, { items: [{ ...finding, disposition: null }], next_cursor: null, scan_state: "completed" }));
    const td = await cell();
    expect(await within(td).findByText("Open")).toBeInTheDocument();
  });

  it("does not call a row the answer omitted open", async () => {
    // A successful answer that never mentions this finding says nothing about it. Mapping absence to Open would claim a
    // state the API did not give, which is the same fault as guessing while the read is in flight.
    setup(json(200, { items: [], next_cursor: null, scan_state: "completed" }));
    const td = await cell();
    expect(await within(td).findByText("Not returned")).toBeInTheDocument();
    expect(td).not.toHaveTextContent("Open");
  });

  it("keeps an explicit open reading Open", async () => {
    setup(json(200, {
      items: [{ ...finding, disposition: { state: "open", reason: "reopened after the fix", expires_at: null, cause: "owner", at: "2026-12-12T09:00:00Z" } }],
      next_cursor: null, scan_state: "completed",
    }));
    const td = await cell();
    expect(await within(td).findByText("Open")).toBeInTheDocument();
  });

  it("shows the decision the API answered, not Open", async () => {
    setup(json(200, {
      items: [{ ...finding, disposition: { state: "accepted_risk", reason: "known", expires_at: null, cause: "owner", at: "2026-12-12T09:00:00Z" } }],
      next_cursor: null, scan_state: "completed",
    }));
    const td = await cell();
    expect(await within(td).findByText("Accepted risk")).toBeInTheDocument();
    expect(td).not.toHaveTextContent("Open");
  });
});
