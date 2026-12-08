import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { checkLabel } from "../findings/rule-names";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:00:00Z" };
const scan = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: "2026-12-02T10:00:00Z" };
const CAP = "CAP-WK-002-npm-lockfile";

const report = {
  schema_version: "1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-02T10:00:00Z",
  snapshot_digest: "a".repeat(64), artifact_version_id: "ver1",
  scopes: [], findings: [],
  coverage: {
    counts: { executed: 1, skipped: 1 },
    records: [
      { check_id: CAP, state: "executed", reason: null, eligible_count: 1, reviewed_count: 1 },
      { check_id: "CAP-WK-001-express-session", state: "skipped", reason: "no matching file", eligible_count: 0, reviewed_count: 0 },
    ],
  },
  not_applicable: [{ check_id: "CAP-WK-003-npm-lifecycle-script", reason: "no package script" }],
  exclusions: [],
  comparison: {}, limitations: ["No model was used."], partial: false, code_index: {},
};

const inventory = {
  artifact_version_id: "ver1",
  snapshot: { id: "snap-1", normalized_digest: "a".repeat(64), created_at: "2026-12-02T09:00:00Z" },
  next_cursor: null,
  items: [
    { path: "package.json", digest: "b".repeat(64), language: null, parse_state: "parsed", eligible_capabilities: [CAP] },
  ],
};

it("sends a review with no published coverage to its status instead of retrying the report", async () => {
  setup("/projects/p1/coverage?review=s1", {
    "GET /v1/projects/p1/scans/s1/report": json(409, { code: "no_report" }),
  });
  expect(await screen.findByRole("link", { name: "Open review status" })).toHaveAttribute("href", "/projects/p1/scans/s1");
  expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
});

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    // A request the test did not answer is a failure, not a silent empty screen: that is how a screen drifts onto a
    // route nobody meant it to call.
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls, router };
}

/** The shell the screen needs: the project, its reviews and one review's report. */
const shell = (over: Record<string, unknown> = {}): Record<string, Handler | Response> => ({
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
  "GET /v1/projects/p1/scans/s1/report": json(200, { ...report, ...over }),
});

describe("coverage and files", () => {
  it("reads the source version the review names, not the newest upload", async () => {
    const { calls } = setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, inventory),
    });

    // The path is on the file row and again in the "which files each check could read" list, so this looks for any.
    expect((await screen.findAllByText("package.json")).length).toBeGreaterThan(0);
    // The version comes from the report. The snapshot list is never read, so the screen cannot offer another snapshot.
    expect(calls).toContain("GET /v1/projects/p1/artifacts/ver1/inventory");
    expect(calls.some((c) => c === "GET /v1/projects/p1/artifacts")).toBe(false);
    expect(screen.queryByLabelText("Snapshot")).toBeNull();
  });

  it("leads with what ran, what did not, and why, in the checks' own names", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, inventory),
    });

    expect(await screen.findByText("1 check executed, 1 check skipped. Completion is not a coverage guarantee.")).toBeInTheDocument();
    const table = screen.getByRole("region", { name: "Checks" });
    // The name, not the registry key; the key stays on the row as the expert's handle.
    expect(within(table).getByText(checkLabel(CAP))).toBeInTheDocument();
    expect(within(table).getByText(CAP)).toBeInTheDocument();
    expect(within(table).getByText("no matching file")).toBeInTheDocument();
    expect(within(table).getByText("skipped")).toBeInTheDocument();
    // A check with nothing to look at is named too, and is not presented as a failure.
    expect(screen.getByText(/no package script/)).toBeInTheDocument();
  });

  it("calls the digest a snapshot digest and counts the files it has loaded", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, inventory),
    });

    const line = await screen.findByText(/file[s]? indexed/);
    // The count follows the files: it is read again once the page arrives.
    await waitFor(() => expect(line.textContent).toContain("1 file indexed"));
    // The digest is the snapshot's, not the artifact version: "source version" is the recorded version, not this.
    expect(line.textContent).toContain("Snapshot digest");
    expect(line.textContent).not.toContain("Source version");
    // One page at a time and no total from the API, so a finished list does not say "so far".
    expect(line.textContent).not.toContain("so far");
  });

  it("says the file count comes from the files loaded so far while another page is open", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, { ...inventory, next_cursor: "c1" }),
    });

    const line = await screen.findByText(/file[s]? indexed/);
    await waitFor(() => expect(line.textContent).toContain("1 file indexed so far"));
  });

  it("reads the exclusions from the top level only, so a moved field cannot look empty without a test noticing", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, {
        ...inventory,
        // Nested where the API does not put them: this must not be read as the review's exclusions.
        items: [{ ...inventory.items[0], exclusions: [{ path: "vendor/min.js", reason: "minified_bundle" }] }],
      }),
    });

    expect((await screen.findAllByText("package.json")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { name: "What this review left out" })).toBeNull();
    expect(screen.queryByText("vendor/min.js")).toBeNull();
  });

  it("says nothing about exclusions or checks when the answer carries neither", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, {
        ...inventory,
        items: [{ path: "package.json", digest: "b".repeat(64), language: null, parse_state: "parsed" }],
      }),
    });

    expect((await screen.findAllByText("package.json")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { name: "What this review left out" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Which files each check could read" })).toBeNull();
    expect(screen.queryByText(/Eligible for/)).toBeNull();
  });

  it("marks a partial run in the same words the results screen uses", async () => {
    setup("/projects/p1/coverage", {
      ...shell({ partial: true }),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, inventory),
    });

    expect(await screen.findByText(/This run is partial: at least one registered check did not run/)).toBeInTheDocument();
  });

  it("never presents eligibility as a result", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, inventory),
    });

    // One files table: the row carries the path, the digest and the checks the file was a candidate for.
    const rows = await screen.findAllByText("package.json");
    const row = rows.map((el) => el.closest("tr")).find((tr) => tr?.textContent?.includes("\u2026")) as HTMLElement;
    expect(row).toBeDefined();
    expect(row.textContent).toContain(`Eligible for ${checkLabel(CAP)}`);
    // Said once on the page, not once per file.
    expect(screen.getAllByText(/Eligibility is not a result/)).toHaveLength(1);
    expect(row.textContent).not.toContain("Eligibility is not a result");
  });

  it("shows no file list when the report does not say which version it read", async () => {
    const { calls } = setup("/projects/p1/coverage", shell({ artifact_version_id: null }));

    expect(await screen.findByText(/did not record which source version it read/)).toBeInTheDocument();
    expect(calls.some((c) => c.includes("/inventory"))).toBe(false);
    // The coverage record is still shown: it does not depend on knowing the version.
    expect(screen.getByRole("region", { name: "Checks" })).toBeInTheDocument();
  });

  it("shows what the review left out, in words, and reads another page of files", async () => {
    const { calls } = setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, {
        ...inventory,
        next_cursor: "c1",
        exclusions: [{ path: "vendor/min.js", reason: "minified_bundle" }, { path: "lib/x.tgz", reason: "nested_archive_not_opened" }],
      }),
      "GET /v1/projects/p1/artifacts/ver1/inventory?cursor=c1": json(200, {
        artifact_version_id: "ver1", snapshot: inventory.snapshot, next_cursor: null,
        items: [{ path: "server/app.js", digest: "c".repeat(64), language: "javascript", parse_state: "parsed" }],
      }),
    });

    expect(await screen.findByText("vendor/min.js")).toBeInTheDocument();
    expect(screen.getByText("a minified bundle")).toBeInTheDocument();
    expect(screen.getByText("a nested archive, not opened")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Load more files" }));
    expect(await screen.findByText("server/app.js")).toBeInTheDocument();
    expect(calls).toContain("GET /v1/projects/p1/artifacts/ver1/inventory?cursor=c1");
  });

  it("tells a review that read this source and indexed nothing apart from one that never ran", async () => {
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, {
        artifact_version_id: "ver1",
        snapshot: { id: "snap-1", normalized_digest: "a".repeat(64), created_at: "2026-12-02T09:00:00Z" },
        next_cursor: null, items: [],
      }),
    });

    expect(await screen.findByText("The review read this source and found no file it could index.")).toBeInTheDocument();
  });

  it("says the files could not be read, and asks again", async () => {
    let asked = 0;
    setup("/projects/p1/coverage", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": () => {
        asked += 1;
        return asked === 1
          ? json(503, { code: "unavailable", message: "The file list could not be read.", request_id: "req-2" })
          : json(200, inventory);
      },
    });

    expect(await screen.findByText(/could not be read/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect((await screen.findAllByText("package.json")).length).toBeGreaterThan(0);
  });

  it("lands the old Inventory address here, keeping the review and the anchor and dropping the snapshot", async () => {
    const { router } = setup("/projects/p1/inventory?review=s1&artifact=ver9#evidence", {
      ...shell(),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, inventory),
    });

    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/p1/coverage"));
    // The review and the anchor are what a link meant. The snapshot is not: this screen has none to switch to.
    expect(router.state.location.search).toBe("?review=s1");
    expect(router.state.location.hash).toBe("#evidence");
    expect(await screen.findByRole("heading", { name: "Coverage and files" })).toBeInTheDocument();
  });
});
