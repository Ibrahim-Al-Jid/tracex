import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

// Saving is the one step of a download a browser has to do, so it is recorded here instead: the assertions are about
// what the screen hands the browser to save, and jsdom has no object URLs to hand it to.
const saved = vi.hoisted(() => vi.fn());
vi.mock("../../../shared/api/download", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../../shared/api/download")>();
  return { ...actual, saveDocument: (blob: Blob, filename: string) => saved(blob, filename) };
});


function setup(path: string, handlers: Record<string, Response | Promise<Response>>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    // A document read (an export) sends no method, which is a GET.
    const key = `${init.method ?? "GET"} ${url}`;
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
    // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
    if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (h === undefined && /^GET .*\/tools$/.test(key)) return json(200, { items: [] });
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    // A promise is a read the test holds open, so the state between asking and answering can be read.
    return h instanceof Promise ? await h : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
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

const twoFindings = {
  ...report,
  findings: [
    report.findings[0],
    {
      ...report.findings[0],
      finding_id: "f2",
      weakness_id: "WK-002",
      severity: "low",
      priority: "P3",
      locator: { path: "src/app.js", start_line: 9, end_line: 9 },
      needs_review: false,
      validation_state: "validated",
      suggested_resolution: "Pin the dependency.",
      evidence: [],
    },
  ],
};

describe("report screen (B3)", () => {
  it("renders the evidence card, the Needs Review label and coverage", async () => {
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, report) });

    expect(await screen.findByRole("heading", { name: "Review results" })).toBeInTheDocument();
    // The check id reads in the row's provenance and again as an option in the check filter, so neither is assumed unique.
    expect(screen.getAllByText("WK-001").length).toBeGreaterThan(0);
    // The finding card and its evidence row both name the place, in the same words.
    expect(screen.getAllByText("src/session.js, line 42").length).toBeGreaterThan(0);
    // The chip on the finding, and a summary that keeps the total and the needs-review subset apart.
    // The chip on the finding, plus the filter option that names the same state.
    expect(screen.getAllByText("Needs review").length).toBeGreaterThan(0);
    // The list opens on All findings and says how much of it is shown.
    expect(screen.getByLabelText("Show")).toHaveValue("all");
    // The count is stated once, in the summary; the line beside the filter adds nothing when nothing is filtered.
    expect(screen.queryByText(/shown/)).not.toBeInTheDocument();
    // One strip carries the four numbers, so the sentence and the per-severity badges that repeated them are gone.
    const strip = screen.getByLabelText("This review in numbers");
    expect(within(strip).getByText("Findings")).toBeInTheDocument();
    expect(within(strip).getAllByRole("definition").map((d) => d.textContent)).toEqual(["1", "1", "1", "1"]);
    // The coverage sentence comes from the recorded outcomes, not from a count of files or of findings.
    expect(within(strip).getByText("Checks run")).toBeInTheDocument();
    expect(within(strip).getByText("Checks skipped")).toBeInTheDocument();
    // The severity reads in the row and again in the pane beside it, which is where the detail of the picked row lives.
    expect(screen.getAllByText("high").length).toBeGreaterThan(0);
    const rows = screen.getByRole("table", { name: "Findings" });
    expect(within(rows).getAllByRole("columnheader").map((h) => h.textContent?.trim()))
      .toEqual(["Severity", "Finding", "File and line", "State", "Priority", "Decision"]);
    // `aria-current`, not `aria-selected`: a row of a plain table has no selected state to carry.
    expect(within(rows).getByRole("row", { current: true })).toHaveTextContent("Session cookie without the Secure attribute");
    const pane = screen.getByRole("complementary", { name: "Finding detail" });
    expect(within(pane).getByText("Set secure: true on the session cookie.")).toBeInTheDocument();
    // The confidence band, the digests and the record ids sit behind the provenance disclosure, not on the card.
    const provenance = screen.getByText("Technical provenance").closest("details") as HTMLElement;
    expect(within(provenance).getByText("medium")).toBeInTheDocument();
    expect(within(provenance).getByText("c".repeat(64))).toBeInTheDocument();
    expect(within(provenance).getByText("f1")).toBeInTheDocument();
    expect(screen.getByText("Set secure: true on the session cookie.")).toBeInTheDocument();
    // A digest reads the same way wherever it appears on the card: twelve characters, no algorithm prefix, full on hover.
    // Nothing on the card prints a digest; the whole value is in provenance.
    expect(screen.queryByText("cccccccccccc…")).not.toBeInTheDocument();
    // Each finding reaches its own screen, and each evidence row its own record, both on this review.
    expect(screen.getByRole("link", { name: "Session cookie without the Secure attribute" }))
      .toHaveAttribute("href", "/projects/p1/findings/f1?review=s1");
    expect(screen.getByRole("link", { name: "Open this evidence record" }))
      .toHaveAttribute("href", "/projects/p1/evidence?review=s1&evidence=e1");
    expect(screen.queryByText(/sha256:/)).not.toBeInTheDocument();
    expect(screen.getByText("CHK-002")).toBeInTheDocument();
    expect(screen.getByText("no supported lockfile found")).toBeInTheDocument();
    expect(screen.getByText(/This run is partial/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export JSON/ })).toBeInTheDocument();
    // The full evidence list stays reachable from the results, on this review, as the expert tool it is.
    expect(screen.getByRole("link", { name: "Browse all evidence of this review" }))
      .toHaveAttribute("href", "/projects/p1/evidence?review=s1");
  });

  it("narrows by severity from the address, counts what is left, and clears every narrowing in one go", async () => {
    setup("/projects/p1/reviews/s1?severity=low", {
      "GET /v1/projects/p1/scans/s1/report": json(200, twoFindings),
    });

    const table = await screen.findByRole("table", { name: "Findings" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(2));
    expect(screen.getByRole("status")).toHaveTextContent("1 of 2 shown");
    expect(screen.getByLabelText("Severity")).toHaveValue("low");
    expect(within(table).getByRole("row", { current: true })).toHaveTextContent("src/app.js");

    // Clearing them puts every finding back and empties the controls that carried them.
    await userEvent.click(screen.getByRole("button", { name: "Reset filters" }));
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(3));
    expect(screen.queryByText(/shown/)).not.toBeInTheDocument();
    expect(screen.getByLabelText("Severity")).toHaveValue("");
  });

  it("narrows by check from the address, and by file from the box beside it", async () => {
    setup("/projects/p1/reviews/s1?check=WK-002", {
      "GET /v1/projects/p1/scans/s1/report": json(200, twoFindings),
    });

    const table = await screen.findByRole("table", { name: "Findings" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(2));
    expect(screen.getByLabelText("Check")).toHaveValue("WK-002");
    expect(screen.getByRole("status")).toHaveTextContent("1 of 2 shown");

    // The file box narrows what is left, and a path that matches nothing says so instead of showing a stale row.
    await userEvent.type(screen.getByLabelText("File"), "nothing-here");
    await waitFor(() => expect(screen.getByText(/No finding in this review matches the state, severity, check and file chosen above/)).toBeInTheDocument());
  });

  it("shows every finding by default, and narrows only when the reader asks", async () => {
    const three = {
      ...report,
      findings: [
        report.findings[0],
        { ...report.findings[0], finding_id: "f2", fingerprint: "fp2", weakness_id: "WK-014", needs_review: true },
        { ...report.findings[0], finding_id: "f3", fingerprint: "fp3", weakness_id: "WK-016", validation_state: "validated", needs_review: false },
      ],
    };
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, three) });

    // The default is every finding, including the two nobody has decided on yet.
    // The summary states the count once; with no filter the line beside it says nothing more.
    const strip = await screen.findByLabelText("This review in numbers");
    expect(within(strip).getAllByRole("definition").map((d) => d.textContent).slice(0, 2)).toEqual(["3", "2"]);
    expect(screen.getByText("Permissive CORS policy with credentials")).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Show"), "needs_review");
    // Narrowed, the line adds what the filter changed and repeats nothing else.
    expect(screen.getByText("2 of 3 shown")).toBeInTheDocument();
    expect(screen.queryByText("Permissive CORS policy with credentials")).not.toBeInTheDocument();

    // A state with nothing in it says so instead of showing an empty page.
    await userEvent.selectOptions(screen.getByLabelText("Show"), "rejected");
    expect(screen.getByText(/No finding in this review matches the state, severity, check and file chosen above/)).toBeInTheDocument();
  });

  it("keeps the run, the source version and the digest in provenance, and says when a report recorded none", async () => {
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, report) });

    const provenance = (await screen.findByText("Source and provenance")).closest("details") as HTMLElement;
    // The exact values are complete here, not truncated on the header.
    expect(within(provenance).getByText("s1")).toBeInTheDocument();
    expect(within(provenance).getByText("r1")).toBeInTheDocument();
    expect(within(provenance).getByText(report.snapshot_digest)).toBeInTheDocument();
    // This fixture is an older report, so it says the version was not recorded instead of inferring one.
    expect(within(provenance).getByText("not recorded by this report")).toBeInTheDocument();
    expect(screen.getByText("Source version not recorded")).toBeInTheDocument();
    // The header no longer prints a truncated digest as prose.
    expect(screen.queryByText(/^snapshot /)).not.toBeInTheDocument();
  });

  it("names the source version when the report carries it", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, artifact_version_id: "av-9" }),
    });

    const provenance = (await screen.findByText("Source and provenance")).closest("details") as HTMLElement;
    expect(within(provenance).getByText("av-9")).toBeInTheDocument();
    expect(screen.getByText("One source version")).toBeInTheDocument();
  });

  it("names the checks coverage ran, and labels the ones this build has no name for", async () => {
    const named = {
      ...report,
      coverage: {
        counts: { executed: 1, skipped: 1 },
        records: [
          { check_id: "CAP-WK-001-express-session", state: "executed", reason: null, eligible_count: 1, reviewed_count: 1 },
          { check_id: "CHK-002", state: "skipped", reason: "no supported lockfile found", eligible_count: 0, reviewed_count: 0 },
        ],
      },
      not_applicable: [{ check_id: "CAP-WK-016-cors-any-origin-credentials", reason: "no express app in the snapshot" }],
    };
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, named) });

    const table = (await screen.findByRole("region", { name: "Coverage" })) as HTMLElement;
    // The check's own name, with its id still on the row for an expert.
    expect(within(table).getByText("Session cookie without the Secure attribute")).toBeInTheDocument();
    expect(within(table).getByText("CAP-WK-001-express-session")).toBeInTheDocument();
    // A code this build does not know is labeled rather than left bare or invented.
    expect(within(table).getByText("CHK-002 (no name recorded in this build)")).toBeInTheDocument();
    // The not-applicable list names its check the same way.
    expect(screen.getByText("Permissive CORS policy with credentials")).toBeInTheDocument();
  });

  it("keeps the findings filter in the address, so a reload lands where the reader was", async () => {
    setup("/projects/p1/reviews/s1?show=needs_review", { "GET /v1/projects/p1/scans/s1/report": json(200, report) });

    // The address chose the filter, so the screen opens narrowed to it rather than resetting to everything.
    expect(await screen.findByLabelText("Show")).toHaveValue("needs_review");
    // The count is stated once, in the summary; the line beside the filter adds nothing when nothing is filtered.
    expect(screen.queryByText(/shown/)).not.toBeInTheDocument();
  });

  it("never lets a run with no findings read as a clean result when it did not finish", async () => {
    const empty = {
      ...report,
      partial: true,
      findings: [],
      coverage: {
        counts: { executed: 1, skipped: 1 },
        records: [
          { check_id: "CHK-001", state: "executed", reason: null, eligible_count: 3, reviewed_count: 3 },
          { check_id: "CHK-002", state: "skipped", reason: "no supported lockfile found", eligible_count: 0, reviewed_count: 0 },
        ],
      },
    };
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, empty) });

    expect(await screen.findByText(/No findings, but this run is partial/)).toBeInTheDocument();
    // And the one sentence that would be good news is nowhere on the screen.
    expect(screen.queryByText(/Every registered check ran and none reported an issue/)).not.toBeInTheDocument();
  });

  it("says no findings plainly when the run finished and every check ran", async () => {
    const clean = {
      ...report,
      partial: false,
      findings: [],
      coverage: {
        counts: { executed: 2, skipped: 0 },
        records: [
          { check_id: "CHK-001", state: "executed", reason: null, eligible_count: 3, reviewed_count: 3 },
          { check_id: "CHK-003", state: "executed", reason: null, eligible_count: 2, reviewed_count: 2 },
        ],
      },
    };
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, clean) });

    expect(await screen.findByText("No findings. Every registered check ran and none reported an issue.")).toBeInTheDocument();
  });

  it("keeps a saved report link alive by landing it on the same review", async () => {
    setup("/projects/p1/scans/s1/report", { "GET /v1/projects/p1/scans/s1/report": json(200, report) });

    // The old address redirects; what a reader sees is the review workspace, for the run the link named.
    expect(await screen.findByRole("heading", { name: "Review results" })).toBeInTheDocument();
    expect(screen.getAllByText("src/session.js, line 42").length).toBeGreaterThan(0);
  });

  it("says the report is not ready while the scan runs", async () => {
    setup("/projects/p1/reviews/s9", {
      "GET /v1/projects/p1/scans/s9/report": json(409, { code: "report_not_ready", message: "The report is not ready yet." }),
    });
    const waiting = await screen.findByText(/still running/);
    expect(waiting.closest('[role="status"]')).not.toBeNull();
  });

  it("says the report could not be read", async () => {
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(500, { detail: "internal_error" }) });

    // A read that failed is not a report that is missing: the screen says the read failed, with the reference.
    expect(await screen.findByRole("alert")).toHaveTextContent(/Something went wrong|ref/);
    expect(screen.queryByRole("button", { name: /Export JSON/ })).not.toBeInTheDocument();
  });

  it("shows the not-applicable checks, the exclusions and the model use the stored report carries", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, {
        ...report,
        coverage: {
          counts: { executed: 1, failed: 1, not_applicable: 1 },
          records: [
            { check_id: "CHK-001", state: "executed", reason: null, eligible_count: 3, reviewed_count: 3 },
            { check_id: "agent:AGT-001", state: "failed", reason: "invalid_model_output", eligible_count: 3, reviewed_count: 0 },
            { check_id: "CHK-009", state: "not_applicable", reason: "no .npmrc in the snapshot", eligible_count: 0, reviewed_count: 0 },
          ],
        },
        not_applicable: [
          { check_id: "CHK-009", reason: "no .npmrc in the snapshot" },
          { check_id: "CHK-010", reason: null },
        ],
        exclusions: [{ path: "vendor/bundle.zip", reason: "nested_archive_not_opened" }],
        model: { provider: "fake", models: ["fake-small"], calls: 8, charged_tokens: 20846, stopped: false },
      }),
    });

    expect(await screen.findByRole("heading", { name: "Not applicable" })).toBeInTheDocument();
    const notApplicable = within(screen.getByRole("list", { name: "Not applicable" }));
    expect(notApplicable.getByText("CHK-009")).toBeInTheDocument();
    expect(notApplicable.getByText(/no \.npmrc in the snapshot/)).toBeInTheDocument();
    expect(notApplicable.getByText(/no reason recorded/)).toBeInTheDocument();

    const exclusions = within(screen.getByRole("list", { name: "Exclusions" }));
    expect(exclusions.getByText("vendor/bundle.zip")).toBeInTheDocument();
    expect(exclusions.getByText("nested_archive_not_opened")).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "Model use" })).toBeInTheDocument();
    expect(screen.getByText(/fake \(fake-small\): 8 calls, 20,846 tokens\./)).toBeInTheDocument();
    // A failed check is a failure, not a neutral chip.
    expect(screen.getByText("failed", { selector: "td span" }).closest("[data-tone]")).toHaveClass("text-danger");
  });

  it("leaves out the sections the report has nothing for", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, not_applicable: [], exclusions: [] }),
    });
    await screen.findByRole("heading", { name: "Coverage" });
    for (const name of ["Not applicable", "Exclusions", "Model use"]) {
      expect(screen.queryByRole("heading", { name })).not.toBeInTheDocument();
    }
  });
});

describe("a degraded review", () => {
  const fallback = {
    unit: "agent:specialist-1", reason: "model_unreachable",
    message: "The model was unreachable, so the static answer stood in for it.",
    degraded: true, model_calls: 2, charged_tokens: 1450,
  };

  it("says so above the findings, with the unit, the reason and what the failed request cost", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, fallbacks: [fallback] }),
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This review is degraded");
    expect(alert).toHaveTextContent("agent:specialist-1");
    expect(alert).toHaveTextContent("model_unreachable");
    expect(alert).toHaveTextContent("2 model calls, 1,450 tokens charged");
    // The copy names the affected unit rather than claiming every finding is deterministic.
    expect(alert).toHaveTextContent("units not named here may have completed their model work");
    // And it is above the findings, because it changes how they are read.
    const findings = screen.getByRole("table", { name: "Findings" });
    expect(alert.compareDocumentPosition(findings) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows the accounting even when the failed request cost nothing", async () => {
    // A zero is information: it says the model was unreachable before any call was charged.
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, fallbacks: [{ ...fallback, model_calls: 0, charged_tokens: 0 }] }),
    });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("0 model calls, 0 tokens charged");
  });

  it("says nothing at all for a review that ran as configured", async () => {
    setup("/projects/p1/reviews/s1", { "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, fallbacks: [] }) });
    await screen.findByRole("heading", { name: "Report summary" });
    expect(screen.queryByText(/This review is degraded/)).toBeNull();
  });
});

describe("an export the server refuses", () => {
  it("shows the server's own message and offers no retry", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      "GET /v1/projects/p1/scans/s1/export": json(409, {
        code: "report_integrity",
        message: "Two code blocks could not be proved, so the export is refused.",
        retryable: false,
        request_id: "req-9",
      }),
    });
    await userEvent.click(await screen.findByRole("button", { name: /Export JSON/ }));
    const line = await screen.findByText(/could not be proved, so the export is refused/);
    expect(line).toBeInTheDocument();
    // A refusal is not a flake: no retry button, and no generic advice about trying again.
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(line).toHaveTextContent("(ref req-9)");
  });

  it("offers a retry when the server says the failure is retryable", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      "GET /v1/projects/p1/scans/s1/export": json(503, {
        code: "store_unavailable", message: "The object store did not answer.", retryable: true,
      }),
    });
    await userEvent.click(await screen.findByRole("button", { name: /Export JSON/ }));
    expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("the SARIF export", () => {
  const sarifBody = '{"version":"2.1.0","runs":[]}';
  const sarif = (headers: Record<string, string> = {}) =>
    new Response(sarifBody, { status: 200, headers: { "Content-Type": "application/sarif+json", ...headers } });

  beforeEach(() => {
    saved.mockClear();
  });

  it("downloads the file under the name the server gave, beside the JSON and PDF exports", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      "GET /v1/projects/p1/scans/s1/report.sarif": sarif({ "Content-Disposition": 'attachment; filename="tracex-r-42.sarif"' }),
    });

    await userEvent.click(await screen.findByRole("button", { name: /Export SARIF/ }));

    await waitFor(() => expect(saved).toHaveBeenCalledTimes(1));
    const [blob, filename] = saved.mock.calls[0]!;
    expect(filename).toBe("tracex-r-42.sarif");
    // The bytes as served: the control saves them, it does not re-encode or read them.
    expect(await (blob as Blob).text()).toBe(sarifBody);
    // The exports that were already there are untouched.
    expect(screen.getByRole("button", { name: /Export JSON/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Export PDF/ })).toBeInTheDocument();
  });

  it("says the export is running while it is, and comes back to idle", async () => {
    let release!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => { release = resolve; });
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      "GET /v1/projects/p1/scans/s1/report.sarif": pending,
    });

    await userEvent.click(await screen.findByRole("button", { name: /Export SARIF/ }));
    const busy = await screen.findByRole("button", { name: /Exporting SARIF/ });
    expect(busy).toBeDisabled();

    release(sarif());
    await waitFor(() => expect(screen.getByRole("button", { name: /Export SARIF/ })).toBeEnabled());
    expect(saved).toHaveBeenCalledTimes(1);
  });

  it("says a review with no report yet has no SARIF file, as a state rather than a failure", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      "GET /v1/projects/p1/scans/s1/report.sarif": json(409, {
        code: "report_not_ready", message: "The report is not ready yet.", request_id: "req-4",
      }),
    });

    await userEvent.click(await screen.findByRole("button", { name: /Export SARIF/ }));

    const line = await screen.findByText(/There is no SARIF file to download/);
    // Announced as a status, not an alert: nothing failed, and there is nothing to try again.
    expect(line).toHaveAttribute("role", "status");
    expect(line).toHaveTextContent("This review is still running");
    expect(line).toHaveTextContent("(ref req-4)");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("does not read a prototype key as the no-report state", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      // `constructor` is a key every object answers to, and it is not one of the two codes that mean "no report".
      "GET /v1/projects/p1/scans/s1/report.sarif": json(409, {
        code: "constructor", message: "The export was refused.", request_id: "req-8",
      }),
    });

    await userEvent.click(await screen.findByRole("button", { name: /Export SARIF/ }));

    const line = await screen.findByText(/The export was refused/);
    // A failure, in the failure branch: the server's message and ref, not the review's "no report yet" sentence.
    expect(line).toHaveAttribute("role", "alert");
    expect(line).toHaveTextContent("The SARIF export could not be downloaded.");
    expect(screen.queryByText(/There is no SARIF file to download/)).toBeNull();
  });

  it("shows the server's own reason when the file cannot be produced", async () => {
    setup("/projects/p1/reviews/s1", {
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
      // 404 is not in the operation's declared responses; the screen reads what the server sent, not the list.
      "GET /v1/projects/p1/scans/s1/report.sarif": json(404, {
        code: "not_found", message: "No such review.", request_id: "req-7",
      }),
    });

    await userEvent.click(await screen.findByRole("button", { name: /Export SARIF/ }));

    const line = await screen.findByText(/No such review/);
    expect(line).toHaveTextContent("The SARIF export could not be downloaded.");
    expect(line).toHaveTextContent("(ref req-7)");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(saved).not.toHaveBeenCalled();
  });
});
