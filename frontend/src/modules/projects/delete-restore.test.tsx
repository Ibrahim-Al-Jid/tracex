import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";
import { restoreWindowFor } from "./restore-window";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = (state: string) => ({ id: "p1", name: "Alpha", state, created_at: "2026-12-01T09:14:00Z" });

/** The server keeps whatever the last lifecycle call did, so a re-read after it agrees with the answer it gave. */
function setup(overrides: Record<string, Handler | Response> = {}) {
  const calls: string[] = [];
  let stored = project("active");
  // A deleted project is not readable any more: the API answers 404 for it and drops it from the list, so the mocks do
  // the same. Anything the screen still shows after a delete has to come from the delete it made, not from a re-read.
  let deleted = false;
  const handlers: Record<string, Handler | Response> = {
    "GET /v1/projects": () => json(200, { items: deleted ? [] : [stored], next_cursor: null }),
    "GET /v1/projects/p1": () => (deleted ? json(404, { code: "not_found", message: "No such project." }) : json(200, stored)),
    "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/model-connections": json(200, { items: [] }),
    "DELETE /v1/projects/p1": () => {
      deleted = true;
      return json(202, { state: "deleting" });
    },
    "POST /v1/projects/p1/restore": () => {
      deleted = false;
      stored = project("active");
      return json(200, stored);
    },
  };
  Object.assign(handlers, overrides);
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter("/projects/p1/settings")} />
    </AppProviders>,
  );
  return { calls };
}

describe("deleting and restoring a project", () => {
  // The restore window a delete opens is kept for the tab, so each test starts without one.
  beforeEach(() => sessionStorage.clear());

  it("asks before deleting, then offers the restore the window allows", async () => {
    const { calls } = setup();

    // Restore is only reachable from the tab that deleted the project, so the panel does not promise it from anywhere.

    fireEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    fireEvent.click(await screen.findByText("Delete project"));
    expect(await screen.findByText("Delete Alpha?")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Yes, delete"));

    expect(await screen.findByText("This project is being deleted")).toBeInTheDocument();
    // Nothing under a deleted project is readable, so the screen says that instead of promising it still is.
    expect(screen.getByText(/are out of reach while it is deleted/)).toBeInTheDocument();
    expect(screen.queryByText(/stay readable/)).not.toBeInTheDocument();
    expect(calls).toContain("DELETE /v1/projects/p1");
    // The screen changed shape, so focus went to the heading that says what happened.
    await waitFor(() => expect(screen.getByRole("heading", { name: "This project is being deleted" })).toHaveFocus());
  });

  it("restores the project and puts the workspace back as it was", async () => {
    const { calls } = setup();

    fireEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(await screen.findByText("Yes, delete"));
    fireEvent.click(await screen.findByText("Restore project"));

    await waitFor(() => expect(calls).toContain("POST /v1/projects/p1/restore"));
    expect(screen.queryByText("This project is being deleted")).not.toBeInTheDocument();
    // Restoring lands on the workspace, which is the page that is readable again; deleting lives on the settings screen.
    expect(await screen.findByRole("heading", { level: 1, name: "Alpha" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Actions for Alpha" })).toBeInTheDocument();
  });

  it("keeps the project when the reader backs out of the confirmation", async () => {
    const { calls } = setup();

    fireEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(screen.getByText("Keep project"));

    expect(screen.queryByText("Delete Alpha?")).not.toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("DELETE"))).toBe(false);
  });

  it("keeps the project and says so when the delete is refused", async () => {
    const { calls } = setup({
      "DELETE /v1/projects/p1": json(409, { code: "scan_running", message: "A review is still running." }),
    });

    fireEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(screen.getByText("Yes, delete"));

    expect(await screen.findByText(/A review is still running\./)).toBeInTheDocument();
    // The confirmation stays open on the refusal, and nothing pretends the deletion started.
    expect(screen.getByText("Delete Alpha?")).toBeInTheDocument();
    expect(screen.queryByText("This project is being deleted")).not.toBeInTheDocument();
    expect(calls).toContain("DELETE /v1/projects/p1");
  });

  it("says the restore window has closed and stops offering a restore", async () => {
    setup({
      "POST /v1/projects/p1/restore": json(410, { code: "restore_window_closed", message: "Synthetic sensitive marker\ninternal detail" }),
    });

    fireEvent.click(await screen.findByRole("button", { name: "Actions for Alpha" }));
    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(await screen.findByText("Yes, delete"));
    fireEvent.click(await screen.findByText("Restore project"));

    // The reason the restore was refused is shown, and the offer goes with it: there is nothing left to restore.
    expect(await screen.findByText(/The restore window has closed\./)).toBeInTheDocument();
    expect(await screen.findByText("This project cannot be brought back.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore project" })).not.toBeInTheDocument();
    // The note that opened this screen is dropped, so a later visit does not offer the same dead restore again.
    await waitFor(() => expect(restoreWindowFor("acc-1", "p1")).toBeNull());
    expect(document.body).not.toHaveTextContent("Synthetic sensitive marker");
    expect(JSON.stringify(sessionStorage)).not.toContain("Synthetic sensitive marker");
  });
});
