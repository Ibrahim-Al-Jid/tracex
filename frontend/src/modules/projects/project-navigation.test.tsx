import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";
import { json } from "../../testing/http";

const report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [], comparison: {}, code_index: {}, limitations: [],
  coverage: { counts: { executed: 0, skipped: 0 }, records: [] }, not_applicable: [], findings: [],
};

type Handler = (init: RequestInit) => Response;
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { router };
}

const shell: Record<string, Handler | Response> = {
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
};

describe("project navigation", () => {
  it("offers the project's sections on every project screen and marks the current one", async () => {
    setup("/projects/p1/overview", shell);

    const sections = within(await screen.findByRole("navigation", { name: "Project sections" }));
    expect(sections.getByRole("link", { name: "Overview" })).toHaveAttribute("href", "/projects/p1/overview");
    // No review yet, so there is nothing for Results to open and it goes where /results used to end up.
    await waitFor(() => expect(sections.getByRole("link", { name: "Findings" })).toHaveAttribute("href", "/projects/p1/reviews"));
    expect(sections.getByRole("link", { name: "Evidence" })).toHaveAttribute("href", "/projects/p1/evidence");
    expect(sections.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
    expect(sections.getByRole("link", { name: "Findings" })).not.toHaveAttribute("aria-current");
  });

  it("points Results straight at the newest finished review, with no redirect in between", async () => {
    setup("/projects/p1/overview", {
      ...shell,
      "GET /v1/projects/p1/scans": json(200, {
        items: [
          // The API answers oldest first.
          { scan_id: "s1", state: "completed", message: "", ended_at: null },
          { scan_id: "s2", state: "completed", message: "", ended_at: null },
          { scan_id: "s3", state: "running", message: "", ended_at: null },
        ],
        next_cursor: null,
      }),
    });

    const sections = within(await screen.findByRole("navigation", { name: "Project sections" }));
    // s3 is still running and has nothing to read, so the newest one that finished is s2.
    await waitFor(() => expect(sections.getByRole("link", { name: "Findings" })).toHaveAttribute("href", "/projects/p1/reviews/s2"));
  });

  it("says the project could not be read", async () => {
    setup("/projects/p1/overview", { ...shell, "GET /v1/projects/p1": json(500, { detail: "internal_error" }) });

    // A failed read of the project says so, and is not dressed up as a project that does not exist.
    // The client retries a server error twice, so this waits out the retries before the screen gives up.
    expect(await screen.findByRole("alert", {}, { timeout: 6000 })).toHaveTextContent(/Something went wrong|ref/);
    expect(screen.queryByText(/does not exist or you do not have access/)).not.toBeInTheDocument();
  });

  it("keeps the same sections on the review results screen and moves the marker with the address", async () => {
    setup("/projects/p1/reviews/s1", {
      ...shell,
      "GET /v1/projects/p1/scans": json(200, {
        items: [{ scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null }],
        next_cursor: null,
      }),
      "GET /v1/projects/p1/scans/s1/report": json(200, report),
    });

    // The results screen itself is drawn, not only its place in the nav, so removing it would fail here.
    expect(await screen.findByRole("heading", { level: 1, name: "Review results" })).toBeInTheDocument();
    const sections = within(screen.getByRole("navigation", { name: "Project sections" }));
    expect(sections.getByRole("link", { name: "Findings" })).toHaveAttribute("aria-current", "page");
    expect(sections.getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
  });

  it("opens the create project dialog from the rail without leaving the project", async () => {
    const { router } = setup("/projects/p1/overview", shell);
    const primary = within(await screen.findByRole("navigation", { name: "Primary" }));
    expect(primary.getByRole("link", { name: "Home" })).toHaveAttribute("href", "/home");
    await userEvent.click(within(screen.getByRole("region", { name: "Projects" })).getByRole("button", { name: "Add project" }));
    expect(await screen.findByLabelText("Project name")).toHaveFocus();
    expect(screen.getByText("GitHub repositories")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/projects/p1/overview");
  });

  it("opens project settings from the section tabs and the project row", async () => {
    setup("/projects/p1/overview", shell);
    expect(await within(await screen.findByRole("main")).findByRole("link", { name: "Project settings" })).toHaveAttribute("href", "/projects/p1/settings");
    await userEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    expect(within(screen.getByRole("region", { name: "Projects" })).getByRole("link", { name: "Project settings" })).toHaveAttribute("href", "/projects/p1/settings");
    expect(within(screen.getByRole("region", { name: "Projects" })).getByRole("link", { name: "Import from GitHub" })).toHaveAttribute("href", "/projects/p1/intake");
  });

  it("gives the rail's settings link a name of its own", async () => {
    setup("/projects/p1/overview", shell);
    await userEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    const rail = within(screen.getByRole("navigation", { name: "Primary" }));
    expect(rail.getByRole("link", { name: "Account settings" })).toHaveAttribute("href", "/settings");
    expect(within(screen.getByRole("region", { name: "Projects" })).getByRole("link", { name: "Project settings" })).toHaveAttribute("href", "/projects/p1/settings");
    // A short "Settings" would read as the start of "Project settings" in a link list, for a screen reader as much as a locator.
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
  });
});
