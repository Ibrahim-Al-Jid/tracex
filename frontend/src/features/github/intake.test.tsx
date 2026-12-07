import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router.eager";

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

function setup(handlers: Record<string, Response | ((init: RequestInit) => Response)>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects/p1/intake")} />
    </AppProviders>,
  );
  return { calls };
}

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T00:00:00Z" };
const installation = {
  id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" },
  state: "active", created_at: "2026-12-01T00:00:00Z",
};
const repository = { repository_id: 7, full_name: "acme/api", private: true, default_branch: "main" };
const account = {
  installation_id: "188919860", account_login: "acme", account_type: "Organization",
  permissions: { contents: "read", metadata: "read" }, suspended: false, registered: true, claimed: true, read_only: true,
};
const commit = "9f1c2b7d4e5a6b8c0d1e2f3a4b5c6d7e8f901234";

function handlers(overrides: Record<string, Response | ((init: RequestInit) => Response)> = {}) {
  return {
    "GET /v1/projects/p1": json(200, project),
    "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
    "GET /v1/github/installations": json(200, { items: [installation], next_cursor: null }),
    "GET /v1/github/available-installations": json(200, { items: [account] }),
    "GET /v1/github/installations/g1/repositories": json(200, { items: [repository] }),
    "GET /v1/github/installations/g1/repositories/acme/api/refs": json(200, { repository: "acme/api", branches: ["main", "release"], tags: ["v1.0.0"] }),
    // A chosen ref resolves to the commit it names now; an empty one resolves the default branch.
    "GET /v1/github/installations/g1/repositories/acme/api/resolve": json(200, { repository: "acme/api", ref: "main", commit, committed_at: "2026-12-01T10:00:00Z" }),
    "GET /v1/github/installations/g1/repositories/acme/api/resolve?ref=main": json(200, { repository: "acme/api", ref: "main", commit, committed_at: "2026-12-01T10:00:00Z" }),
    "GET /v1/github/installations/g1/repositories/acme/api/resolve?ref=refs%2Ftags%2Fv1.0.0": json(200, { repository: "acme/api", ref: "refs/tags/v1.0.0", commit, committed_at: null }),
    "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
    "POST /v1/projects/p1/assets": json(201, { id: "a9", identifier: "acme/api", kind: "source" }),
    ...overrides,
  };
}

describe("github intake (B7)", () => {
  it("imports the chosen repository at the chosen commit", async () => {
    let body: unknown = null;
    const { calls } = setup(handlers({
      "POST /v1/projects/p1/github-intakes": (init) => {
        body = JSON.parse(init.body as string);
        return json(201, { artifact_id: "art1", artifact_version_id: "ver1", reused: false, repository: "acme/api", commit, ref: "main" });
      },
    }));

    // The account login is the name; the numeric installation id is not what a person looks for.
    expect(await screen.findByText("acme")).toBeInTheDocument();
    const picker = await screen.findByLabelText("Repository");
    await waitFor(() => expect(picker).toBeEnabled());
    await userEvent.selectOptions(picker, "acme/api");
    // The commit is resolved and shown before the import can be started.
    expect(await screen.findByText(/Will read commit/)).toHaveTextContent(`committed 01 Dec 2026`);
    await userEvent.selectOptions(screen.getByLabelText("Branch or tag"), "main");
    await userEvent.click(screen.getByRole("button", { name: "Import repository" }));

    await waitFor(() => expect(body).toEqual({
      asset_id: "a9", github_connection_id: "g1", repository: "acme/api", ref: "main",
    }));
    // The repository name is the asset's name, so the import creates the source it needs.
    expect(calls).toContain("POST /v1/projects/p1/assets");
    const result = await screen.findByText(/Imported acme\/api at/);
    expect(result.textContent).toContain(commit.slice(0, 12));
    expect(result.textContent).toContain("from main");
  });

  it("names the commit without a date when GitHub reports none", async () => {
    setup(handlers());

    const picker = await screen.findByLabelText("Repository");
    await waitFor(() => expect(picker).toBeEnabled());
    await userEvent.selectOptions(picker, "acme/api");
    await userEvent.selectOptions(await screen.findByLabelText("Branch or tag"), "refs/tags/v1.0.0");

    // A tag whose payload carries no committer date still says which commit will be read, and says nothing it does not know.
    const line = await screen.findByText(/Will read commit/);
    expect(line.textContent).toContain(commit.slice(0, 12));
    expect(line.textContent).not.toContain("committed");
  });

  it("reuses the source asset an earlier import created", async () => {
    let body: unknown = null;
    const { calls } = setup(handlers({
      "GET /v1/projects/p1/assets": json(200, { items: [{ id: "a1", identifier: "acme/api", kind: "source" }], next_cursor: null }),
      "POST /v1/projects/p1/github-intakes": (init) => {
        body = JSON.parse(init.body as string);
        return json(201, { artifact_id: "art1", artifact_version_id: "ver1", reused: true, repository: "acme/api", commit, ref: "main" });
      },
    }));

    const picker = await screen.findByLabelText("Repository");
    await waitFor(() => expect(picker).toBeEnabled());
    await userEvent.selectOptions(picker, "acme/api");
    await userEvent.click(screen.getByRole("button", { name: "Import repository" }));

    await waitFor(() => expect(body).toEqual({
      asset_id: "a1", github_connection_id: "g1", repository: "acme/api", ref: null,
    }));
    expect(calls).not.toContain("POST /v1/projects/p1/assets");
    expect(await screen.findByText(/already stored, so they were reused/)).toBeInTheDocument();
  });

  it("registers an installation id and lists it", async () => {
    let registered = false;
    let body: unknown = null;
    setup({
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/installations": () => json(200, { items: registered ? [installation] : [], next_cursor: null }),
      "GET /v1/github/available-installations": () => json(200, { items: registered ? [account] : [] }),
      "POST /v1/github/installations": (init) => { body = JSON.parse(init.body as string); registered = true; return json(201, installation); },
    });

    expect(await screen.findByText(/No GitHub account has given TraceX access yet/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Installation id"), "188919860");
    await userEvent.click(screen.getByRole("button", { name: "Register installation" }));
    await waitFor(() => expect(body).toEqual({ installation_id: "188919860" }));
    expect(await screen.findByText("acme")).toBeInTheDocument();
  });

  it("refuses a non-numeric installation id before any request", async () => {
    const { calls } = setup(handlers());
    await screen.findByText("acme");
    await userEvent.type(screen.getByLabelText("Installation id"), "acme");
    await userEvent.click(screen.getByRole("button", { name: "Register installation" }));
    expect(await screen.findByText(/numeric installation id/)).toBeInTheDocument();
    expect(calls).not.toContain("POST /v1/github/installations");
  });

  it("says the App is not configured instead of waiting on a list that will never come", async () => {
    setup({
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/installations": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/available-installations": json(503, {
        code: "github_not_configured", message: "GitHub intake is not set up on this server.", request_id: "req-7",
      }),
    });

    expect((await screen.findByRole("alert")).textContent).toContain("not set up on this server");
    // The repository picker is not loading anything: there is no account it could ask about.
    const picker = screen.getByLabelText("Repository");
    expect(picker).toBeDisabled();
    expect(picker.textContent).toContain("Connect a GitHub account first");
    expect(picker.textContent).not.toContain("Loading repositories");
  });

  it("asks for a connected account before a repository can be chosen", async () => {
    setup({
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/installations": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/available-installations": json(200, { items: [] }),
    });
    expect(await screen.findByText(/No GitHub account has given TraceX access yet/)).toBeInTheDocument();
    expect(screen.getByText("Connect a GitHub account to choose a repository.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import repository" })).toBeDisabled();
  });

  it("connects an account the App can see, without asking for a numeric id", async () => {
    let body: unknown = null;
    const seen: string[] = [];
    setup({
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/installations": json(200, { items: [], next_cursor: null }),
      "GET /v1/github/available-installations": json(200, { items: [{ ...account, registered: false }] }),
      "POST /v1/github/installations": (init) => {
        body = JSON.parse(init.body as string);
        seen.push("registered");
        return json(201, installation);
      },
      "GET /v1/github/installations/g1/repositories": json(200, { items: [repository] }),
    "GET /v1/github/installations/g1/repositories/acme/api/refs": json(200, { repository: "acme/api", branches: ["main", "release"], tags: ["v1.0.0"] }),
    // A chosen ref resolves to the commit it names now; an empty one resolves the default branch.
    "GET /v1/github/installations/g1/repositories/acme/api/resolve": json(200, { repository: "acme/api", ref: "main", commit, committed_at: "2026-12-01T10:00:00Z" }),
    "GET /v1/github/installations/g1/repositories/acme/api/resolve?ref=main": json(200, { repository: "acme/api", ref: "main", commit, committed_at: "2026-12-01T10:00:00Z" }),
    "GET /v1/github/installations/g1/repositories/acme/api/resolve?ref=refs%2Ftags%2Fv1.0.0": json(200, { repository: "acme/api", ref: "refs/tags/v1.0.0", commit, committed_at: null }),
    });

    // The row names the account and its kind, and offers one action: connect it.
    const row = (await screen.findByText("acme")).closest("li") as HTMLElement;
    expect(row.textContent).toContain("Organization");
    expect(row.textContent).toContain("not connected");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(body).toEqual({ installation_id: "188919860" }));
    expect(await screen.findByText(/is connected\. Choose a repository to import\./)).toBeInTheDocument();
  });

  it("explains a repository list GitHub no longer grants", async () => {
    setup(handlers({
      "GET /v1/github/installations/g1/repositories": json(409, {
        code: "github_access_revoked", message: "GitHub no longer gives TraceX access to this installation.", request_id: "req-3",
      }),
    }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("no longer gives TraceX access");
    expect(alert.textContent).toContain("req-3");
  });

  it("explains an import the server cannot run", async () => {
    setup(handlers({
      "POST /v1/projects/p1/github-intakes": json(503, {
        code: "github_not_configured", message: "GitHub intake is not set up on this server.", request_id: "req-4",
      }),
    }));
    const picker = await screen.findByLabelText("Repository");
    await waitFor(() => expect(picker).toBeEnabled());
    await userEvent.selectOptions(picker, "acme/api");
    await userEvent.click(screen.getByRole("button", { name: "Import repository" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("not set up on this server");
  });

  it("shows an installation as revoked after the repository list reports it", async () => {
    let revoked = false;
    setup(handlers({
      "GET /v1/github/installations": () => json(200, { items: [{ ...installation, state: revoked ? "revoked" : "active" }], next_cursor: null }),
      "GET /v1/github/installations/g1/repositories": () => {
        revoked = true;
        return json(409, { code: "github_access_revoked", message: "GitHub no longer gives TraceX access to this installation.", request_id: "req-5" });
      },
    }));
    expect(await screen.findByText("revoked")).toBeInTheDocument();
    expect((await screen.findByRole("alert")).textContent).toContain("no longer gives TraceX access");
    expect(screen.getByRole("button", { name: "Import repository" })).toBeDisabled();
  });

  it("shows an installation as revoked after an import reports it", async () => {
    let revoked = false;
    setup(handlers({
      "GET /v1/github/installations": () => json(200, { items: [{ ...installation, state: revoked ? "revoked" : "active" }], next_cursor: null }),
      "POST /v1/projects/p1/github-intakes": () => {
        revoked = true;
        return json(409, { code: "github_access_revoked", message: "GitHub no longer gives TraceX access to this installation.", request_id: "req-6" });
      },
    }));
    const picker = await screen.findByLabelText("Repository");
    await waitFor(() => expect(picker).toBeEnabled());
    await userEvent.selectOptions(picker, "acme/api");
    await userEvent.click(screen.getByRole("button", { name: "Import repository" }));
    expect(await screen.findByText("revoked")).toBeInTheDocument();
    expect((await screen.findByRole("alert")).textContent).toContain("no longer gives TraceX access");
    expect(screen.getByRole("button", { name: "Import repository" })).toBeDisabled();
  });
});
