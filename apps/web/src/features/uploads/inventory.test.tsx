import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const artifact = (version: string, digest: string) => ({
  artifact_id: `art-${version}`, artifact_version_id: version, asset_id: "a1", kind: "archive",
  digest, size_bytes: 2048, created_at: "2026-12-01T09:00:00Z",
});
const snapshot = { id: "snap-1", normalized_digest: "f".repeat(64), created_at: "2026-12-02T10:00:00Z" };
const file = (path: string, over: Record<string, unknown> = {}) => ({ path, digest: "d".repeat(64), language: "javascript", parse_state: "parsed", ...over });

function setup(handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter("/projects/p1/inventory")} />
    </AppProviders>,
  );
  return { calls };
}

const shell: Record<string, Handler | Response> = {
  "GET /v1/projects/p1": json(200, project),
  // Oldest first, the way the API pages snapshots; the inventory opens the newest, which is the last one listed.
  "GET /v1/projects/p1/artifacts": json(200, { items: [artifact("ver1", "1".repeat(64)), artifact("ver2", "2".repeat(64))], next_cursor: null }),
};

describe("inventory view", () => {
  it("reads the newest snapshot's inventory and lists what was indexed", async () => {
    const { calls } = setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", snapshot, next_cursor: null,
        items: [file("server/app.js"), file("package.json", { language: null, parse_state: "skipped" })],
      }),
    });

    expect(await screen.findByText("server/app.js")).toBeInTheDocument();
    expect(screen.getByText("package.json")).toBeInTheDocument();
    expect(screen.getByText(/2 files indexed/)).toBeInTheDocument();
    expect(calls).toContain("GET /v1/projects/p1/artifacts/ver2/inventory");
  });

  it("counts the files it has loaded while another page is still coming", async () => {
    let page = 0;
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": () => {
        page += 1;
        return page === 1
          ? json(200, { artifact_version_id: "ver2", snapshot, next_cursor: "cur-2", items: [file("server/app.js")] })
          : json(200, { artifact_version_id: "ver2", snapshot, next_cursor: null, items: [file("package.json")] });
      },
    });

    // The API sends no total, so a count with a page still to come says how much of it the reader is looking at.
    expect(await screen.findByText(/· 1 file indexed so far$/)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Load more files" }));

    expect(await screen.findByText(/· 2 files indexed$/)).toBeInTheDocument();
  });

  it("shows what the review left out, with the reason in words, when the answer carries it", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", snapshot, next_cursor: null,
        items: [file("server/app.js")],
        exclusions: [
          { path: "node_modules/left-pad/index.js", reason: "dependency_directory" },
          { path: "dist/app.min.js", reason: "minified_bundle" },
          { path: "vendor/bundle.tar", reason: "nested_archive_not_opened" },
          { path: "vendor/odd.bin", reason: "reason_this_build_does_not_know" },
        ],
      }),
    });

    expect(await screen.findByRole("heading", { name: "What this review left out" })).toBeInTheDocument();
    expect(screen.getByText("node_modules/left-pad/index.js")).toBeInTheDocument();
    // The three codes the API defines are read as words; a code this build does not know is shown as itself.
    expect(screen.getByText("in a dependency directory")).toBeInTheDocument();
    expect(screen.getByText("a minified bundle")).toBeInTheDocument();
    expect(screen.getByText("a nested archive, not opened")).toBeInTheDocument();
    expect(screen.getByText("reason_this_build_does_not_know")).toBeInTheDocument();
  });

  it("shows the checks each file is eligible for, and the same answer per check", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", snapshot, next_cursor: null,
        items: [
          { ...file("package-lock.json"), eligible_capabilities: ["CAP-WK-002-npm-lockfile", "CAP-WK-002-npm-lockfile"] },
          { ...file("server/app.js"), eligible_capabilities: ["CAP-WK-002-npm-lockfile", "CAP-WK-001-secrets"] },
          { ...file("README.md"), eligible_capabilities: [] },
        ],
      }),
    });

    // Per file, as the API sends it. A repeated id is read once, so it is listed once.
    expect(await screen.findByText(/Eligible for CAP-WK-002-npm-lockfile, CAP-WK-001-secrets/)).toBeInTheDocument();
    expect(screen.queryByText(/CAP-WK-002-npm-lockfile, CAP-WK-002-npm-lockfile/)).not.toBeInTheDocument();
    // The checks sit outside the path's break-anywhere span, so a long id breaks at its hyphens instead of mid-word.
    const pathCell = screen.getAllByText("server/app.js").find((el) => el.className.includes("break-all"));
    expect(pathCell).toBeDefined();
    expect(pathCell).toHaveTextContent(/^server\/app\.js$/);
    expect(screen.getByText(/Eligible for CAP-WK-002-npm-lockfile, CAP-WK-001-secrets/).closest(".break-all")).toBeNull();
    // Nothing is on a later page here, so the derived section does not call itself partial.
    expect(screen.queryByText(/Built from the files loaded so far/)).not.toBeInTheDocument();
    // And the other way round, derived here: for each check, the files it covers, in the order the files came.
    expect(screen.getByRole("heading", { name: "Checks and the files they cover" })).toBeInTheDocument();
    expect(screen.getByText("CAP-WK-001-secrets")).toBeInTheDocument();
    // The file row, and the check that covers only it.
    expect(screen.getAllByText("server/app.js").length).toBeGreaterThan(1);
    expect(screen.getByText("package-lock.json, server/app.js")).toBeInTheDocument();
  });

  it("says the derived checks come from the files loaded so far while a page is still open", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", snapshot, next_cursor: "page-2",
        items: [{ ...file("server/app.js"), eligible_capabilities: ["CAP-WK-001-secrets"] }],
      }),
    });

    // A check whose files sit on the next page cannot be listed yet, so the section says it is partial, as the count does.
    expect(await screen.findByText(/1 file indexed so far/)).toBeInTheDocument();
    expect(screen.getByText(/Built from the files loaded so far/)).toBeInTheDocument();
  });

  it("says nothing about exclusions or checks when the answer carries neither", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, { artifact_version_id: "ver2", snapshot, next_cursor: null, items: [file("server/app.js")] }),
    });

    // An older answer, without the arrays: the screen is exactly what it was, with nothing invented to fill the gap.
    expect(await screen.findByText("server/app.js")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What this review left out" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Checks and the files they cover" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Eligible for/)).not.toBeInTheDocument();
  });

  it("reads the exclusions from the top level only, so a moved field cannot look empty without a test noticing", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", next_cursor: null, items: [file("server/app.js")],
        // The same list one level down: nothing is shown, because the reader reads the top level and nothing else.
        snapshot: { ...snapshot, exclusions: [{ path: "node_modules/left-pad/index.js", reason: "dependency_directory" }] },
      }),
    });

    expect(await screen.findByText("server/app.js")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What this review left out" })).not.toBeInTheDocument();
  });

  it("reads another snapshot when the reader picks one", async () => {
    const { calls } = setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, { artifact_version_id: "ver2", snapshot, next_cursor: null, items: [file("server/app.js")] }),
      "GET /v1/projects/p1/artifacts/ver1/inventory": json(200, { artifact_version_id: "ver1", snapshot: null, next_cursor: null, items: [] }),
    });

    fireEvent.change(await screen.findByLabelText("Snapshot"), { target: { value: "ver1" } });

    expect(await screen.findByText("No review has read this snapshot yet, so there is nothing indexed to show.")).toBeInTheDocument();
    await waitFor(() => expect(calls).toContain("GET /v1/projects/p1/artifacts/ver1/inventory"));
  });

  it("tells a review that indexed nothing apart from one that never ran", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, { artifact_version_id: "ver2", snapshot, next_cursor: null, items: [] }),
    });

    expect(await screen.findByText("A review read this snapshot and found no file it could index.")).toBeInTheDocument();
    expect(screen.queryByText("No review has read this snapshot yet, so there is nothing indexed to show.")).not.toBeInTheDocument();
  });

  it("says the inventory could not be read and asks again", async () => {
    let attempt = 0;
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": () => {
        attempt += 1;
        return attempt === 1
          ? json(500, { detail: "internal_error" })
          : json(200, { artifact_version_id: "ver2", snapshot, next_cursor: null, items: [file("server/app.js")] });
      },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(/ref/);
    expect(screen.queryByText("No review has read this snapshot yet, so there is nothing indexed to show.")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("server/app.js")).toBeInTheDocument();
  });
});
