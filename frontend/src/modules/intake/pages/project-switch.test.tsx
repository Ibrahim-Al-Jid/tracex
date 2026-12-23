import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { accountBody, json } from "../../../testing/http";

/**
 * A project change on the intake address leaves nothing of the first project on the page: the picker offers the second
 * project's own repository, and the result the page shows is that project's own import.
 *
 * It reads that behaviour rather than one mechanism behind it. The page renders its loading block while the second
 * project is read, which unmounts the panel before any state could be carried over, and both panels are also keyed by
 * their project where the page mounts them; so this passes with any one of those in place, and it is not a proof of the
 * `RouteTransition` pathname key on its own.
 */

const project = (id: string, name: string) => ({ id, name, state: "active", created_at: "2026-12-01T00:00:00Z" });
const installation = {
  id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" },
  state: "active", created_at: "2026-12-01T00:00:00Z",
};
const account = {
  installation_id: "188919860", account_login: "acme", account_type: "Organization",
  permissions: { contents: "read", metadata: "read" }, suspended: false, registered: true, claimed: true, read_only: true,
};
const repository = (fullName: string) => ({
  repository_id: fullName.length, full_name: fullName, private: true, default_branch: "main",
});
// Two commits, so an answer from one project cannot be read as the other project's answer.
const alphaCommit = "9f1c2b7d4e5a6b8c0d1e2f3a4b5c6d7e8f901234";
const betaCommit = "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d";

function setup() {
  const calls: string[] = [];
  const handlers: Record<string, Response> = {
    "GET /v1/account": json(200, accountBody()),
    "GET /v1/model-connections": json(200, { items: [] }),
    "GET /v1/projects/p1": json(200, project("p1", "Alpha")),
    "GET /v1/projects/p2": json(200, project("p2", "Beta")),
    "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p2/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p2/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p2/assets": json(200, { items: [], next_cursor: null }),
    "POST /v1/projects/p1/assets": json(201, { id: "a1", identifier: "alpha/api", kind: "source" }),
    "POST /v1/projects/p2/assets": json(201, { id: "a2", identifier: "beta/api", kind: "source" }),
    "GET /v1/github/installations": json(200, { items: [installation], next_cursor: null }),
    "GET /v1/github/available-installations": json(200, { items: [account] }),
    "GET /v1/github/installations/g1/repositories": json(200, { items: [repository("alpha/api"), repository("beta/api")], next_cursor: null }),
    "GET /v1/github/installations/g1/repositories/alpha/api/refs": json(200, { repository: "alpha/api", branches: ["main"], tags: [] }),
    "GET /v1/github/installations/g1/repositories/alpha/api/resolve?ref=main": json(200, { repository: "alpha/api", ref: "main", commit: alphaCommit, committed_at: "2026-12-01T10:00:00Z" }),
    "GET /v1/github/installations/g1/repositories/beta/api/refs": json(200, { repository: "beta/api", branches: ["main"], tags: [] }),
    "GET /v1/github/installations/g1/repositories/beta/api/resolve?ref=main": json(200, { repository: "beta/api", ref: "main", commit: betaCommit, committed_at: "2026-12-02T10:00:00Z" }),
    "POST /v1/projects/p1/github-intakes": json(201, { artifact_id: "art1", artifact_version_id: "ver1", reused: false, repository: "alpha/api", commit: alphaCommit, ref: "main" }),
    // Beta's import is one the server already holds, so Beta's answer is worded differently from Alpha's.
    "POST /v1/projects/p2/github-intakes": json(201, { artifact_id: "art2", artifact_version_id: "ver2", reused: true, repository: "beta/api", commit: betaCommit, ref: "main" }),
  };
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && handlers[key] === undefined
      ? json(200, { account_id: "acc-1", csrf_token: "tok" })
      : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return h.clone();
  });
  const router = createTestRouter("/projects/p1/intake");
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { calls, router };
}

async function importRepository(repository: string) {
  const picker = await screen.findByLabelText("Repository");
  await waitFor(() => expect(picker).toBeEnabled());
  await userEvent.selectOptions(picker, repository);
  await userEvent.selectOptions(await screen.findByLabelText("Branch or tag"), "main");
  await userEvent.click(await screen.findByRole("button", { name: "Import repository" }));
}

describe("the intake page across a project change", () => {
  it("reads the second project's own repository and result after a project change", async () => {
    const { calls, router } = setup();

    await importRepository("alpha/api");
    const first = await screen.findByText(/Imported alpha\/api at/);
    expect(first.textContent).toContain(alphaCommit.slice(0, 12));

    await act(async () => { await router.navigate("/projects/p2/intake"); });

    // The page is Beta's, and so is what it holds: no repository chosen, and no result from Alpha's import.
    expect(await screen.findByText("Beta")).toBeInTheDocument();
    const picker = await screen.findByLabelText("Repository");
    await waitFor(() => expect(picker).toBeEnabled());
    expect(picker).toHaveValue("");
    expect(screen.queryAllByRole("status")).toEqual([]);

    // Beta's own import, answered in Beta's own words.
    await importRepository("beta/api");
    const second = await screen.findByText(/Imported beta\/api at/);
    expect(second.textContent).toContain(betaCommit.slice(0, 12));
    expect(second.textContent).toContain("from main");
    expect(second.textContent).toContain("already stored, so they were reused");
    expect(calls).toContain("POST /v1/projects/p2/github-intakes");
    expect(calls.filter((c) => c === "POST /v1/projects/p1/github-intakes")).toHaveLength(1);
  });
});
