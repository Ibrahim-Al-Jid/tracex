import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router";

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

function setup(path: string, handlers: Record<string, Response>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return h.clone();
  });
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
}

const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "partial", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: true, exclusions: [], comparison: {}, code_index: {},
  findings: [
    {
      finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-001", validation_state: "needs_review",
      locator: { path: "src/session.js", start_line: 42, end_line: 42 }, evidence_digest: "b".repeat(64),
      merged_observations: 2, severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1",
      needs_review: true, lifecycle: "new", suggested_resolution: "Set secure: true on the session cookie.",
      evidence: [{ id: "e1", locator: { path: "src/session.js", start_line: 42 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
    },
  ],
  coverage: {
    counts: { executed: 1, skipped: 1 },
    records: [
      { check_id: "CHK-001", state: "executed", reason: null, eligible_count: 3, reviewed_count: 3 },
      { check_id: "CHK-002", state: "skipped", reason: "no supported lockfile found", eligible_count: 0, reviewed_count: 0 },
    ],
  },
  not_applicable: [], limitations: ["check CHK-002 did not run: no supported lockfile found"],
};

describe("report screen (B3)", () => {
  it("renders the evidence card, the Needs Review label and coverage", async () => {
    setup("/projects/p1/scans/s1/report", { "GET /v1/projects/p1/scans/s1/report": json(200, report) });

    expect(await screen.findByRole("heading", { name: "Report" })).toBeInTheDocument();
    expect(screen.getByText("WK-001")).toBeInTheDocument();
    expect(screen.getByText("src/session.js:42")).toBeInTheDocument();
    expect(screen.getAllByText("Needs review").length).toBeGreaterThan(1); // the chip on the finding plus the summary label
    expect(screen.getByText("high")).toBeInTheDocument();
    expect(screen.getByText("medium")).toBeInTheDocument();
    expect(screen.getByText("Set secure: true on the session cookie.")).toBeInTheDocument();
    expect(screen.getByText("CHK-002")).toBeInTheDocument();
    expect(screen.getByText("no supported lockfile found")).toBeInTheDocument();
    expect(screen.getByText(/This run is partial/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export JSON/ })).toBeInTheDocument();
  });

  it("says the report is not ready while the scan runs", async () => {
    setup("/projects/p1/scans/s9/report", {
      "GET /v1/projects/p1/scans/s9/report": json(409, { code: "report_not_ready", message: "The report is not ready yet." }),
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("still running");
  });
});
