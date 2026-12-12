import { QueryClient } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../../modules/authentication/api";
import { AppProviders, createQueryClient } from "../../providers/providers";
import { createTestRouter } from "../router.eager";
import { reviewWorkspaceTarget } from "./review-workspace-target";
import { json } from "../../../testing/http";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = (id: string) => ({ scan_id: id, state: "completed", message: "The review finished.", ended_at: null });
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 0, skipped: 0 }, records: [] }, not_applicable: [], findings: [],
};

function renderAt(path: string, scans: unknown[], calls: string[] = []) {
  const fetchFn = async (url: string, init: RequestInit) => {
    calls.push(`${init.method} ${url}`);
    const key = `${init.method} ${url}`;
    if (key === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
    if (key === "GET /v1/projects") return json(200, { items: [project], next_cursor: null });
    if (key === "GET /v1/projects/p1") return json(200, project);
    if (key === "GET /v1/projects/p1/scans") return json(200, { items: scans, next_cursor: null });
    if (key.startsWith("GET /v1/projects/p1/scans/") && key.endsWith("/report")) return json(200, report);
    // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
    // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
    if (/^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (/^GET .*\/tools$/.test(key)) return json(200, { items: [] });
    throw new Error(`unexpected request ${key}`);
  };
  const client = createApiClient(fetchFn as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
  return calls;
}

describe("the findings address", () => {
  it("builds a target that carries the query and the fragment the link came with", () => {
    expect(reviewWorkspaceTarget("p1", "s1", "", "")).toBe("/projects/p1/reviews/s1");
    expect(reviewWorkspaceTarget("p1", "s1", "?show=needs_review", "")).toBe("/projects/p1/reviews/s1?show=needs_review");
    expect(reviewWorkspaceTarget("p1", "s1", "", "#coverage")).toBe("/projects/p1/reviews/s1#coverage");
    expect(reviewWorkspaceTarget("p1", "s1", "?show=needs_review", "#coverage")).toBe(
      "/projects/p1/reviews/s1?show=needs_review#coverage",
    );
  });

  it("lands a saved findings link on that review's results, and never fetches the old list", async () => {
    const calls = renderAt("/projects/p1/findings?review=s1", [scan("s1")]);
    expect(await screen.findByRole("heading", { name: "Review results" })).toBeInTheDocument();
    await vi.waitFor(() => expect(calls).toContain("GET /v1/projects/p1/scans/s1/report"));
    // The old list route is gone. The review's own findings route is read, because a decision in force on a finding is
    // a person's and is not stored inside the report, so the results read it beside the report.
    expect(calls.filter((c) => c.includes("/findings") && !c.includes("/scans/s1/findings"))).toEqual([]);
  });

  it("goes to the newest review when the link names none", async () => {
    const calls = renderAt("/projects/p1/findings", [scan("s1"), scan("s2")]);
    expect(await screen.findByRole("heading", { name: "Review results" })).toBeInTheDocument();
    await vi.waitFor(() => expect(calls).toContain("GET /v1/projects/p1/scans/s2/report"));
  });

  it("goes to the review history when the project has no review at all", async () => {
    const calls = renderAt("/projects/p1/findings", []);
    expect(await screen.findByRole("heading", { name: "Reviews" })).toBeInTheDocument();
    expect(calls.filter((c) => c.endsWith("/report"))).toEqual([]);
  });
});
