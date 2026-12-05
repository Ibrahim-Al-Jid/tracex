import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = (state: string) => ({ id: "p1", name: "Alpha", state, created_at: "2026-12-01T09:14:00Z" });

/** The server keeps whatever the last lifecycle call did, so a re-read after it agrees with the answer it gave. */
function setup(overrides: Record<string, Handler | Response> = {}) {
  const calls: string[] = [];
  let stored = project("active");
  const handlers: Record<string, Handler | Response> = {
    "GET /v1/projects": () => json(200, { items: [stored], next_cursor: null }),
    "GET /v1/projects/p1": () => json(200, stored),
    "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/model-connections": json(200, { items: [] }),
    "DELETE /v1/projects/p1": () => {
      stored = project("deleting");
      return json(202, { id: "p1", state: "deleting", purge_after: "2026-12-09T10:00:00Z" });
    },
    "POST /v1/projects/p1/restore": () => {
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
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter("/projects/p1/overview")} />
    </AppProviders>,
  );
  return { calls };
}

describe("deleting and restoring a project", () => {
  it("asks before deleting, then offers the restore the window allows", async () => {
    const { calls } = setup();

    fireEvent.click(await screen.findByText("Delete project"));
    expect(await screen.findByText("Delete Alpha?")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Yes, delete"));

    expect(await screen.findByText("This project is being deleted")).toBeInTheDocument();
    expect(calls).toContain("DELETE /v1/projects/p1");
    // The delete is announced, not only drawn.
    await waitFor(() => expect(screen.getByRole("status")).toHaveFocus());
  });

  it("restores the project and puts the workspace back as it was", async () => {
    const { calls } = setup();

    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(await screen.findByText("Yes, delete"));
    fireEvent.click(await screen.findByText("Restore project"));

    expect(await screen.findByText("Delete project")).toBeInTheDocument();
    expect(calls).toContain("POST /v1/projects/p1/restore");
    expect(screen.queryByText("This project is being deleted")).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { level: 1, name: "Alpha" })).toBeInTheDocument();
  });

  it("keeps the project when the reader backs out of the confirmation", async () => {
    const { calls } = setup();

    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(screen.getByText("Keep project"));

    expect(screen.queryByText("Delete Alpha?")).not.toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("DELETE"))).toBe(false);
  });

  it("keeps the project and says so when the delete is refused", async () => {
    const { calls } = setup({
      "DELETE /v1/projects/p1": json(409, { code: "scan_running", message: "A review is still running." }),
    });

    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(screen.getByText("Yes, delete"));

    expect(await screen.findByText(/A review is still running\./)).toBeInTheDocument();
    // The confirmation stays open on the refusal, and nothing pretends the deletion started.
    expect(screen.getByText("Delete Alpha?")).toBeInTheDocument();
    expect(screen.queryByText("This project is being deleted")).not.toBeInTheDocument();
    expect(calls).toContain("DELETE /v1/projects/p1");
  });

  it("says the restore window has closed and leaves the project as it was", async () => {
    setup({
      "POST /v1/projects/p1/restore": json(410, { code: "restore_window_closed", message: "The restore window has closed." }),
    });

    fireEvent.click(await screen.findByText("Delete project"));
    fireEvent.click(await screen.findByText("Yes, delete"));
    fireEvent.click(await screen.findByText("Restore project"));

    expect(await screen.findByText(/The restore window has closed\./)).toBeInTheDocument();
    expect(screen.getByText("This project is being deleted")).toBeInTheDocument();
  });
});
