import { QueryClient } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

type Handler = (init: RequestInit) => Response;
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
  evidence: [
    { id: "e1", locator: { path: "server.js", start_line: 6, end_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" },
    { id: "e2", locator: { path: "app.js", start_line: 4 }, content_digest: "d".repeat(64), source_kind: "tool_observation" },
  ],
};

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : handlers[key];
    // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
    // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
    if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (h === undefined && /^GET .*\/tools$/.test(key)) return json(200, { items: [] });
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter(path)} /></AppProviders>);
}

const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 1, skipped: 0 }, records: [{ check_id: "CHK-001", state: "executed", reason: null, eligible_count: 1, reviewed_count: 1 }] },
  not_applicable: [],
  findings: [
    {
      finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-014", validation_state: "needs_review",
      locator: { path: "server.js", start_line: 6, end_line: 6 }, evidence_digest: "c".repeat(64), merged_observations: 1,
      severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1", needs_review: true, lifecycle: "new",
      suggested_resolution: "Remove httpOnly: false so the session cookie is not readable from page scripts.",
      evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
    },
  ],
};

const shell: Record<string, Handler | Response> = {
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
  "GET /v1/projects/p1/scans/s1/report": json(200, report),
};

describe("finding detail", () => {
  it("shows the finding's states and the evidence the review stored", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, finding),
    });

    const main = within(await screen.findByRole("main"));
    // The heading is the issue, not its registry key, and the key stays beside it as secondary text.
    expect(await main.findByRole("heading", { name: "Session cookie without the HttpOnly attribute" })).toBeInTheDocument();
    // The check key is provenance now, not a label on the page face.
    const provenance = main.getByText("Technical provenance").closest("details") as HTMLElement;
    expect(within(provenance).getByText("WK-014")).toBeInTheDocument();
    // What the check observed, in words a reader can act on.
    expect(main.getByText(/disables the HttpOnly cookie attribute/)).toBeInTheDocument();
    // Where it looked, said the way the rest of the app says it: once at the top, once on the evidence row itself.
    expect(main.getAllByText("server.js, line 6")).toHaveLength(2);
    expect(main.getByText("high")).toBeInTheDocument();
    expect(main.getByText("Needs review")).toBeInTheDocument();
    expect(main.getByText("P1")).toBeInTheDocument();
    // The fix the review supplied, on the screen where the reader decides what to do about it.
    expect(main.getByText("Suggested fix")).toBeInTheDocument();
    expect(main.getByText(/Remove httpOnly: false/)).toBeInTheDocument();
    expect(main.getByText("62.50")).toBeInTheDocument();

    const evidence = main.getByRole("heading", { name: "Evidence" }).parentElement;
    expect(evidence).not.toBeNull();
    expect(within(evidence as HTMLElement).getByText("server.js, line 6")).toBeInTheDocument();
    expect(within(evidence as HTMLElement).getByText("app.js, line 4")).toBeInTheDocument();
    // The full digest is one hover away, and the source text is stated as not kept rather than invented.
    expect(within(evidence as HTMLElement).getByText("cccccccccccc…")).toHaveAttribute("title", "c".repeat(64));
    expect(within(evidence as HTMLElement).getByText("dddddddddddd…")).toHaveAttribute("title", "d".repeat(64));
    expect(within(evidence as HTMLElement).getByText(/the code around the line is in the Code section above/i))
      .toBeInTheDocument();
    // Each row reaches its own record on this review.
    const links = within(evidence as HTMLElement).getAllByRole("link", { name: "Open this evidence record" });
    expect(links).toHaveLength(2);
    expect(links[0]).toHaveAttribute("href", "/projects/p1/evidence?review=s1&evidence=e1");
    expect(links[1]).toHaveAttribute("href", "/projects/p1/evidence?review=s1&evidence=e2");
  });

  it("keeps two observations at one location apart instead of merging them", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, {
        ...finding,
        evidence: [
          { id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" },
          { id: "e2", locator: { path: "server.js", start_line: 6 }, content_digest: "d".repeat(64), source_kind: "agent_observation" },
        ],
      }),
    });

    const main = within(await screen.findByRole("main"));
    const evidence = (await main.findByRole("heading", { name: "Evidence" })).parentElement as HTMLElement;
    // One location, said once, with the count of records the review stored there.
    expect(within(evidence).getAllByText("server.js, line 6")).toHaveLength(1);
    expect(within(evidence).getByText("2 observations at this location")).toBeInTheDocument();
    // Both records survive, each with its own kind, digest and record link.
    expect(within(evidence).getByText("tool_observation")).toBeInTheDocument();
    expect(within(evidence).getByText("agent_observation")).toBeInTheDocument();
    const links = within(evidence).getAllByRole("link", { name: "Open this evidence record" });
    expect(links.map((l) => l.getAttribute("href"))).toEqual([
      "/projects/p1/evidence?review=s1&evidence=e1",
      "/projects/p1/evidence?review=s1&evidence=e2",
    ]);
  });

  it("renders the page when the report body carries no limitations list", async () => {
    const reportWithoutLimitations = { ...report } as Record<string, unknown>;
    delete reportWithoutLimitations.limitations;
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, finding),
      "GET /v1/projects/p1/scans/s1/report": json(200, reportWithoutLimitations),
    });

    const main = within(await screen.findByRole("main"));
    // A report body with no limitations array leaves the code section empty; it does not lose the page.
    expect(await main.findByRole("heading", { name: "Evidence" })).toBeInTheDocument();
    expect(main.queryByText(/Cannot read properties of undefined/i)).toBeNull();
  });

  it("says a finding with no evidence rows cannot be verified", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, { ...finding, evidence: [] }),
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByText(/carries no evidence rows, so there is no location to check/)).toBeInTheDocument();
  });

  it("says so when this build has no name or meaning for the code, instead of inventing one", async () => {
    setup("/projects/p1/findings/f9?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f9": json(200, { ...finding, finding_id: "f9", weakness_id: "WK-999" }),
    });

    const main = within(await screen.findByRole("main"));
    // An unknown code is still shown as itself: in the heading, in the breadcrumb and in provenance.
    expect((await main.findAllByText("WK-999")).length).toBeGreaterThanOrEqual(2);
    expect(main.getByText("(no name recorded in this build)")).toBeInTheDocument();
    expect(main.getByText(/no description recorded for this check/)).toBeInTheDocument();
  });

  it("reads the review named in the address", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, finding),
    });
    // The review is named by when it ran, not by its id.
    expect(await screen.findByText(/Reviewed /)).toBeInTheDocument();
  });

  it("shows no suggested fix when the review's report is not readable, without inventing one", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, finding),
      "GET /v1/projects/p1/scans/s1/report": json(409, { code: "report_not_ready", message: "The report is not ready yet." }),
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByRole("heading", { name: "Session cookie without the HttpOnly attribute" })).toBeInTheDocument();
    expect(main.queryByText("Suggested fix")).not.toBeInTheDocument();
  });

  it("asks for no report at all when no review is selected, rather than for an empty id", async () => {
    // Rendering alone cannot catch this: the value is read through data?, so a 404 on `/scans//report` looks like
    // "nothing to show". This asserts the request was never made.
    const calls: string[] = [];
    const f = vi.fn(async (url: string, init: RequestInit) => {
      calls.push(`${init.method} ${url}`);
      const key = `${init.method} ${url}`;
      const handlers: Record<string, Response> = {
        "GET /v1/session": SESSION.clone(),
        "GET /v1/projects/p1": json(200, project),
        "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
      };
      const h = handlers[key];
      // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
      // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
      if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
      if (h === undefined && /^GET .*\/tools$/.test(key)) return json(200, { items: [] });
      if (h === undefined) throw new Error(`unexpected request ${key}`);
      return h;
    });
    const client = createApiClient(f as unknown as typeof fetch);
    const queryClient: QueryClient = createQueryClient();
    render(
      <AppProviders client={client} queryClient={queryClient}>
        <RouterProvider router={createTestRouter("/projects/p1/findings/f1")} />
      </AppProviders>,
    );

    // The project has no reviews, so there is no review to read a report for.
    expect(await screen.findByText("This project has no review to read a finding from.")).toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/report"))).toEqual([]);
    expect(calls.filter((c) => c.includes("scans//"))).toEqual([]);
  });

  it("says a finding that is not this project's does not exist", async () => {
    setup("/projects/p1/findings/other?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/other": json(404, { code: "not_found", message: "Not found." }),
    });
    const notice = await screen.findByText(/does not belong to this project or does not exist/);
    expect(notice.closest('[role="status"]')).not.toBeNull();
  });

  it("shows a failed read and offers a retry", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(500, { code: "internal_error", message: "The finding could not be read.", request_id: "r4" }),
    });
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The finding could not be read.");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("says there is no review to read a finding from", async () => {
    setup("/projects/p1/findings/f1", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    });
    expect(await screen.findByText("This project has no review to read a finding from.")).toBeInTheDocument();
  });

  it("shows the code block the report kept, and repeats the report's own note about blocks it could not keep", async () => {
    setup("/projects/p1/findings/f1?review=s1", {
      ...shell,
      "GET /v1/projects/p1/scans/s1/findings/f1": json(200, finding),
      "GET /v1/projects/p1/scans/s1/report": json(200, {
        ...report,
        limitations: ["code blocks: 1 finding(s) show no block (size_cap)"],
        findings: [
          {
            ...report.findings[0],
            snippet_status: "shown",
            snippet: {
              path: "server.js", start_line: 6, end_line: 6, digest: "c".repeat(64), masked_lines: 0,
              verification: "digest_verified",
              lines: [
                { number: 5, text: "app.use(session({", offending: false },
                { number: 6, text: "  cookie: { httpOnly: false },", offending: true },
              ],
            },
          },
        ],
      }),
    });

    const main = within(await screen.findByRole("main"));
    const code = (await main.findByRole("heading", { name: "Code" })).parentElement as HTMLElement;
    expect(within(code).getByText("lines 6-6")).toBeInTheDocument();
    expect(within(code).getByText("digest-verified against the scan")).toBeInTheDocument();
    expect(within(code).getByText("cookie: { httpOnly: false },")).toBeInTheDocument();
    // The report's own sentence about a block it could not keep, as written, not a count derived from it.
    expect(within(code).getByText("code blocks: 1 finding(s) show no block (size_cap)")).toBeInTheDocument();
  });
});
