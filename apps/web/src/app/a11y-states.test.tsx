import axe from "axe-core";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../api/client";
import { AppProviders, createQueryClient } from "./providers";
import { createTestRouter } from "./router";

/**
 * The B5 axe pass covers the first state of five screens. The regression pass (B7) adds the screens it left out
 * (scan, report, not found) and the states people actually meet: empty, failed, revoked, partial, a form that is
 * open. Colour contrast and target size need layout and stay with the manual audit, as in a11y.test.tsx.
 */
const OPTIONS: axe.RunOptions = { rules: { "color-contrast": { enabled: false }, "target-size": { enabled: false } } };
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const session = json(200, { account_id: "acc-1", csrf_token: "tok" });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };
const err = (status: number, code: string, message: string) => json(status, { code, message, request_id: "req-1" });

type Handler = Response | ((init: RequestInit) => Response);

function setup(path: string, handlers: Record<string, Handler>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = key === "GET /v1/session" && !handlers[key] ? session.clone() : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
}

async function expectNoViolations() {
  const { violations } = await axe.run(document.body, OPTIONS);
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

const stage = (id: string, label: string, state: string, reason: string | null = null, message: string | null = null) => ({
  stage: id, label, state, message, reason_code: reason, started_at: null, ended_at: null,
});

const scanStatus = {
  scan_id: "s1", state: "completed", message: "The review finished.", partial: false, started_at: "2026-12-03T10:00:00Z",
  ended_at: "2026-12-03T10:05:00Z", failure: null, report_available: true, agents: [],
  stages: [stage("ingest", "Prepare source", "completed", null, "Source prepared."), stage("static_analysis", "Static analysis", "completed"), stage("report", "Publish report", "completed")],
};

const finding = {
  finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-001", validation_state: "needs_review",
  locator: { path: "src/session.js", start_line: 42, end_line: 44 }, evidence_digest: "b".repeat(64), merged_observations: 2,
  severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1", needs_review: true, lifecycle: "new",
  suggested_resolution: "Set secure: true on the session cookie.",
  evidence: [{ id: "e1", locator: { path: "src/session.js", start_line: 42 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
};

const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "partial", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: true, comparison: {}, code_index: {},
  findings: [finding],
  coverage: {
    counts: { executed: 1, failed: 1, not_applicable: 1 },
    records: [
      { check_id: "CHK-001", state: "executed", reason: null, eligible_count: 3, reviewed_count: 3 },
      { check_id: "agent:AGT-001", state: "failed", reason: "invalid_model_output", eligible_count: 3, reviewed_count: 0 },
      { check_id: "CHK-009", state: "not_applicable", reason: "no .npmrc in the snapshot", eligible_count: 0, reviewed_count: 0 },
    ],
  },
  not_applicable: [{ check_id: "CHK-009", reason: "no .npmrc in the snapshot" }],
  exclusions: [{ path: "vendor/bundle.zip", reason: "nested_archive_not_opened" }],
  model: { provider: "fake", models: ["fake-small"], calls: 8, charged_tokens: 20846, stopped: false },
  limitations: ["agent:AGT-001 did not finish (invalid_model_output)"],
};

const connections = [
  { id: "c-ready-0001", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" },
  { id: "c-bad-00002", provider: "openai", status: "invalid", created_at: "2026-12-01T00:00:00Z", error_code: "provider_rejected_key", message: "The provider rejected this key." },
  { id: "c-pend-0003", provider: "gemini", status: "pending_verification", created_at: "2026-12-01T00:00:00Z" },
];

describe("accessibility of the remaining screens and states (B7)", () => {
  it("scan screen, finished with specialists and the report link", async () => {
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...scanStatus,
        agents: [
          { agent_id: "AGT-001", name: "Source specialist", state: "completed", reason_code: null, message: null, started_at: null, ended_at: null, model_calls: 2, tokens: 1200 },
          { agent_id: "AGT-002", name: "Dependency specialist", state: "skipped", reason_code: "no_lockfile", message: "No lockfile was found.", started_at: null, ended_at: null, model_calls: 0, tokens: 0 },
        ],
      }),
    });
    await screen.findByRole("link", { name: /Open report/ });
    await expectNoViolations();
  });

  it("scan screen, running with a cancel button", async () => {
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...scanStatus, state: "running", report_available: false, ended_at: null,
        stages: [stage("ingest", "Prepare source", "completed"), stage("static_analysis", "Static analysis", "running"), stage("report", "Publish report", "queued")],
      }),
    });
    await screen.findByRole("button", { name: "Cancel scan" });
    await expectNoViolations();
  });

  it("scan screen, failed with the safe reason code", async () => {
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...scanStatus, state: "failed", report_available: false, partial: true,
        failure: { reason_code: "tool_timeout", message: "The analysis tool ran out of time." },
        stages: [stage("ingest", "Prepare source", "completed"), stage("static_analysis", "Static analysis", "failed", "tool_timeout"), stage("report", "Publish report", "skipped", "upstream_failed")],
      }),
    });
    await screen.findByText("reason: tool_timeout");
    await expectNoViolations();
  });

  it("scan screen, a scan that does not exist", async () => {
    setup("/projects/p1/scans/nope", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/nope/status": err(404, "not_found", "Not found."),
    });
    await screen.findByText(/does not exist or you do not have access/);
    await expectNoViolations();
  });

  it("report screen, partial with findings, exclusions, not applicable and model use", async () => {
    setup("/projects/p1/scans/s1/report", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
    });
    await screen.findByRole("heading", { name: "Model use" });
    await expectNoViolations();
  });

  it("report screen, no findings and nothing left out", async () => {
    setup("/projects/p1/scans/s1/report", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, status: "completed", partial: false, findings: [], not_applicable: [], exclusions: [], model: undefined, limitations: [] }),
    });
    await screen.findByText(/No findings in this run/);
    await expectNoViolations();
  });

  it("report screen, not ready and without a stored report", async () => {
    setup("/projects/p1/scans/s1/report", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/report": err(409, "report_not_ready", "The report is not ready yet."),
    });
    await screen.findByText(/still running/);
    await expectNoViolations();
  });

  it("report screen, an export that fails", async () => {
    const original = globalThis.fetch;
    globalThis.fetch = vi.fn(async () => err(500, "internal", "Something failed.")) as unknown as typeof fetch;
    try {
      setup("/projects/p1/scans/s1/report", {
        "GET /v1/projects/p1": json(200, project),
        "GET /v1/projects/p1/scans/s1/report": json(200, report),
      });
      await userEvent.click(await screen.findByRole("button", { name: /Export JSON/ }));
      await screen.findByText(/The export could not be downloaded/);
      await expectNoViolations();
    } finally {
      globalThis.fetch = original;
    }
  });

  it("not-found page", async () => {
    setup("/no/such/page", {});
    await screen.findByRole("heading");
    await expectNoViolations();
  });

  it("projects screen, empty", async () => {
    setup("/projects", { "GET /v1/projects": json(200, { items: [], next_cursor: null }) });
    await screen.findByText("No projects yet", { selector: "p" });
    await expectNoViolations();
  });

  it("settings, with connections in every state, the toggle on and the rotate form open", async () => {
    setup("/settings", {
      "GET /v1/model-connections": json(200, { items: connections }),
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: true }),
    });
    await userEvent.click(await screen.findByRole("button", { name: "Rotate key for openai" }));
    await screen.findByLabelText("New API key");
    await waitFor(() => expect(screen.getByLabelText("Send source code to the model")).toBeChecked());
    await expectNoViolations();
  });

  it("settings, when both lists fail to load", async () => {
    setup("/settings", {
      "GET /v1/model-connections": err(500, "internal", "Something failed."),
      "GET /v1/account/code-sharing": err(500, "internal", "Something failed."),
    });
    await waitFor(() => expect(screen.getAllByRole("alert").length).toBeGreaterThanOrEqual(2), { timeout: 5000 });
    await expectNoViolations();
  });

  it("settings, a failed change to code sharing", async () => {
    setup("/settings", {
      "GET /v1/model-connections": json(200, { items: [] }),
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
      "PUT /v1/account/code-sharing": err(500, "internal", "Something failed."),
    });
    await userEvent.click(await screen.findByLabelText("Send source code to the model"));
    await screen.findByRole("alert");
    await expectNoViolations();
  });

  it("workspace, with a scan history, a snapshot and no ready connection", async () => {
    setup("/projects/p1/overview", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [{ artifact_id: "a", artifact_version_id: "v", asset_id: "as", kind: "source", digest: "0123456789abcdef0123456789abcdef", size_bytes: 2048, created_at: "2026-12-01T09:00:00Z" }], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [{ scan_id: "s1", state: "failed", message: "The review stopped.", ended_at: null }, { scan_id: "s2", state: "running", message: "Running.", ended_at: null }], next_cursor: null }),
      "GET /v1/model-connections": json(200, { items: [connections[1]] }),
    });
    await screen.findByText(/No ready connection/);
    await expectNoViolations();
  });

  it("workspace, when its lists fail to load", async () => {
    setup("/projects/p1/overview", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": err(500, "internal", "Something failed."),
      "GET /v1/projects/p1/scans": err(500, "internal", "Something failed."),
      "GET /v1/model-connections": err(500, "internal", "Something failed."),
    });
    await waitFor(() => expect(screen.getAllByRole("alert").length).toBeGreaterThanOrEqual(3), { timeout: 5000 });
    await expectNoViolations();
  });

  it("workspace, a project the account cannot open", async () => {
    setup("/projects/p1/overview", { "GET /v1/projects/p1": err(404, "not_found", "Not found.") });
    await screen.findByText(/does not exist or you do not have access/);
    await expectNoViolations();
  });

  it("github intake, with no installation yet", async () => {
    setup("/projects/p1/intake", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/github/installations": json(200, { items: [], next_cursor: null }),
    });
    await screen.findByText(/No installation yet/);
    await expectNoViolations();
  });

  it("github intake, with a revoked installation and a refused id", async () => {
    setup("/projects/p1/intake", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/github/installations": json(200, { items: [{ id: "g1", installation_id: "188919860", permissions: {}, state: "revoked", created_at: "2026-12-01T00:00:00Z" }], next_cursor: null }),
    });
    await screen.findByText("Installation 188919860");
    await userEvent.type(screen.getByLabelText("Installation id"), "abc");
    await userEvent.click(screen.getByRole("button", { name: "Register installation" }));
    await screen.findByText(/Use the numeric installation id/);
    await expectNoViolations();
  });

  it("github intake, after an import", async () => {
    setup("/projects/p1/intake", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
      "POST /v1/projects/p1/assets": json(201, { id: "a9", identifier: "acme/api", kind: "source" }),
      "GET /v1/github/installations": json(200, { items: [{ id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" }, state: "active", created_at: "2026-12-01T00:00:00Z" }], next_cursor: null }),
      "GET /v1/github/installations/g1/repositories": json(200, { items: [{ repository_id: 7, full_name: "acme/api", private: true, default_branch: "main" }] }),
      "POST /v1/projects/p1/github-intakes": json(201, { artifact_id: "art1", artifact_version_id: "ver1", reused: true, repository: "acme/api", commit: "9f1c2b7d4e5a6b8c0d1e2f3a4b5c6d7e8f901234", ref: "main" }),
    });
    const picker = await screen.findByLabelText("Repository", { exact: true });
    await waitFor(() => expect(picker).toBeEnabled());
    await userEvent.selectOptions(picker, "acme/api");
    await userEvent.click(screen.getByRole("button", { name: "Import repository" }));
    await screen.findByText(/Imported acme\/api at/);
    await expectNoViolations();
  });
});
