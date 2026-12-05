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

  it("shows what the review left out and the checks it measured, when the answer carries them", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", snapshot, next_cursor: null,
        items: [file("server/app.js")],
        // The two lists the contract does not carry yet: the review's own exclusions and its capability records.
        exclusions: [{ path: "node_modules/left-pad/index.js", reason: "dependency_directory" }],
        capabilities: [
          { capability_id: "CAP-SQLI", state: "applicable", reason: null, eligible: ["server/app.js"] },
          { capability_id: "CAP-LOCKFILE", state: "skipped", reason: "no supported lockfile found", eligible: [] },
        ],
      }),
    });

    expect(await screen.findByRole("heading", { name: "What this review left out" })).toBeInTheDocument();
    expect(screen.getByText("node_modules/left-pad/index.js")).toBeInTheDocument();
    expect(screen.getByText("dependency_directory")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Checks this snapshot was measured against" })).toBeInTheDocument();
    expect(screen.getByText("CAP-SQLI")).toBeInTheDocument();
    expect(screen.getByText("applicable")).toBeInTheDocument();
    expect(screen.getByText("no supported lockfile found")).toBeInTheDocument();
  });

  it("says nothing about exclusions or checks when the answer does not carry them", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, { artifact_version_id: "ver2", snapshot, next_cursor: null, items: [file("server/app.js")] }),
    });

    // The screen behaves exactly as it did before the lists existed: no heading, no empty section, no invented value.
    expect(await screen.findByText("server/app.js")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What this review left out" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Checks this snapshot was measured against" })).not.toBeInTheDocument();
  });

  it("reads the two lists from the top level only, so a moved field cannot look empty without a test noticing", async () => {
    setup({
      ...shell,
      "GET /v1/projects/p1/artifacts/ver2/inventory": json(200, {
        artifact_version_id: "ver2", next_cursor: null, items: [file("server/app.js")],
        // The same lists one level down: nothing is shown, because the reader reads the top level and nothing else.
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
