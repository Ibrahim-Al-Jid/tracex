import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

/**
 * Identifiers belong in provenance, not in prose. Real data gives these fields UUIDs, so this suite drives the three
 * screens that show them with UUIDs and fails if one reaches the page face. It is a rule about all three at once,
 * because the defect it guards was one screen at a time and each screen had its own idea of where an id was fine.
 */
const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const SCAN = "6e17fc34-1111-4a2b-9c3d-000000000001";
const FINDING = "b0bc8914-2222-4b3c-8d4e-000000000002";
const OCCURRENCE = "c1d2e3f4-3333-4c4d-8e5f-000000000003";
const EVIDENCE = "d4e5f6a7-4444-4d5e-9f60-000000000004";
const ARTIFACT_VERSION = "e7f8a9b0-5555-4e6f-8a71-000000000005";
const DIGEST = "a".repeat(64);

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scans = { items: [{ scan_id: SCAN, state: "completed", message: "The review finished.", ended_at: "2026-12-03T10:20:00Z" }], next_cursor: null };
const report = {
  schema_version: "report-1", run_id: "r1", scan_id: SCAN, status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: DIGEST, artifact_version_id: ARTIFACT_VERSION, scopes: [], partial: false, exclusions: [],
  comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 1, skipped: 0 }, records: [{ check_id: "CAP-WK-014-session-cookie-httponly", state: "executed", reason: null, eligible_count: 1, reviewed_count: 1 }] },
  not_applicable: [],
  findings: [
    {
      finding_id: FINDING, fingerprint: "fp1", weakness_id: "WK-014", validation_state: "needs_review",
      locator: { path: "server.js", start_line: 6, end_line: 6 }, evidence_digest: DIGEST, merged_observations: 1,
      severity: "high", confidence: "medium", priority: "P1", occurrence_id: OCCURRENCE, needs_review: true, lifecycle: "new",
      suggested_resolution: "Remove httpOnly: false.",
      evidence: [{ id: EVIDENCE, locator: { path: "server.js", start_line: 6 }, content_digest: DIGEST, source_kind: "tool_observation" }],
    },
  ],
};
const finding = {
  finding_id: FINDING, occurrence_id: OCCURRENCE, weakness_id: "WK-014", validation_state: "needs_review",
  observation_state: "observed", severity: "high", priority: "P1", confidence: "medium", score: 62.5,
  evidence: [{ id: EVIDENCE, locator: { path: "server.js", start_line: 6 }, content_digest: DIGEST, source_kind: "tool_observation" }],
};

/** Every leaf of text that a reader can see, except what is inside a provenance disclosure. */
function rawIdProse(): string[] {
  const found: string[] = [];
  for (const el of Array.from(document.querySelectorAll("body *"))) {
    if (el.closest("details") !== null) continue;
    if (el.children.length > 0) continue;
    const text = el.textContent ?? "";
    if (UUID.test(text)) found.push(text.trim().slice(0, 140));
  }
  return found;
}

function setup(path: string) {
  const handlers: Record<string, Response> = {
    "GET /v1/session": json(200, { account_id: "acc-1", csrf_token: "tok" }),
    "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
    "GET /v1/projects/p1": json(200, project),
    "GET /v1/projects/p1/scans": json(200, scans),
    [`GET /v1/projects/p1/scans/${SCAN}/report`]: json(200, report),
    [`GET /v1/projects/p1/scans/${SCAN}/findings/${FINDING}`]: json(200, finding),
    [`GET /v1/projects/p1/scans/${SCAN}/evidence`]: json(200, { items: [{ id: EVIDENCE, locator: { path: "server.js", start_line: 6 }, content_digest: DIGEST, source_kind: "tool_observation" }], next_cursor: null }),
    [`GET /v1/projects/p1/scans/${SCAN}/evidence/${EVIDENCE}`]: json(200, { id: EVIDENCE, locator: { path: "server.js", start_line: 6 }, content_digest: DIGEST, source_kind: "tool_observation" }),
  };
  const f = async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = handlers[key];
    // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
    // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
    if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (h === undefined && /^GET .*\/tools$/.test(key)) return json(200, { items: [] });
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return h.clone();
  };
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
}

describe("identifiers stay in provenance", () => {
  it("keeps them off the results screen", async () => {
    setup(`/projects/p1/reviews/${SCAN}`);
    await screen.findByRole("heading", { name: "Review results" });
    expect(rawIdProse()).toEqual([]);
  });

  it("keeps them off the finding screen", async () => {
    setup(`/projects/p1/findings/${FINDING}?review=${SCAN}`);
    await screen.findByRole("heading", { name: "Session cookie without the HttpOnly attribute" });
    expect(rawIdProse()).toEqual([]);
  });

  it("keeps them off the evidence screen, including the review picker", async () => {
    setup(`/projects/p1/evidence?review=${SCAN}`);
    await screen.findByRole("heading", { name: "Evidence" });
    expect(rawIdProse()).toEqual([]);
    // The picker names the review it is showing rather than printing its id.
    expect(await screen.findByLabelText("Review")).toHaveDisplayValue(/Latest review|Review of /);
  });
});
