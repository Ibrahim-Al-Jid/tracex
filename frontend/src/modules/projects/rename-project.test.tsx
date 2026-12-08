import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = (name = "Alpha") => ({ id: "p1", name, state: "active", created_at: "2026-12-01T09:14:00Z" });

function setup(handlers: Record<string, Handler | Response>) {
  const calls: { key: string; body: string | null }[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push({ key, body: typeof init.body === "string" ? init.body : null });
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  // Renaming a project lives on the project's settings screen, so that is the screen under test.
  const router = createTestRouter("/projects/p1/settings");
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls };
}

const shell: Record<string, Handler | Response> = {
  "GET /v1/projects": json(200, { items: [project()], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project()),
  "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
  "GET /v1/model-connections": json(200, { items: [] }),
};

describe("renaming a project", () => {
  it("sends the new name and shows it, with focus on the heading it now carries", async () => {
    // The server holds the new name from the rename on, so a re-read after it agrees with the answer to the PATCH.
    let stored = "Alpha";
    const { calls } = setup({
      ...shell,
      "GET /v1/projects/p1": () => json(200, project(stored)),
      "GET /v1/projects": () => json(200, { items: [project(stored)], next_cursor: null }),
      "PATCH /v1/projects/p1": () => {
        stored = "Beta";
        return json(200, project(stored));
      },
    });

    fireEvent.click(await screen.findByRole("button", { name: "Rename" }));
    const field = screen.getByLabelText("Project name");
    expect(field).toHaveValue("Alpha");
    fireEvent.change(field, { target: { value: "  Beta  " } });
    // jsdom does not implement a submit button's default action, so the form's submit is dispatched directly.
    fireEvent.submit(screen.getByText("Save name").closest("form")!);

    const heading = await screen.findByRole("heading", { level: 1, name: "Beta" });
    await waitFor(() => expect(heading).toHaveFocus());

    const patch = calls.find((c) => c.key === "PATCH /v1/projects/p1");
    expect(patch).toBeDefined();
    // The name is sent trimmed: the server validates the same rule, so the client does not send what it would refuse.
    expect(JSON.parse(patch!.body ?? "{}")).toEqual({ name: "Beta" });
    expect(screen.queryByText("Rename project")).not.toBeInTheDocument();
  });

  it("refuses an empty name without asking the server", async () => {
    const { calls } = setup(shell);

    fireEvent.click(await screen.findByRole("button", { name: "Rename" }));
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "   " } });
    // jsdom does not implement a submit button's default action, so the form's submit is dispatched directly.
    fireEvent.submit(screen.getByText("Save name").closest("form")!);

    expect(await screen.findByText("Enter a project name.")).toBeInTheDocument();
    expect(calls.some((c) => c.key.startsWith("PATCH"))).toBe(false);
    expect(screen.getByLabelText("Project name")).toHaveAttribute("aria-invalid", "true");
  });

  it("says what went wrong when the server refuses the rename", async () => {
    setup({
      ...shell,
      "PATCH /v1/projects/p1": json(422, { code: "invalid_project_name", message: "That name cannot be used." }),
    });

    fireEvent.click(await screen.findByRole("button", { name: "Rename" }));
    fireEvent.change(screen.getByLabelText("Project name"), { target: { value: "Beta" } });
    // jsdom does not implement a submit button's default action, so the form's submit is dispatched directly.
    fireEvent.submit(screen.getByText("Save name").closest("form")!);

    expect(await screen.findByText(/That name cannot be used\./)).toBeInTheDocument();
    // The dialog stays open with the name in it, so the reader can correct it rather than start again.
    expect(screen.getByText("Rename project")).toBeInTheDocument();
    expect(screen.getByLabelText("Project name")).toHaveValue("Beta");
  });
});
