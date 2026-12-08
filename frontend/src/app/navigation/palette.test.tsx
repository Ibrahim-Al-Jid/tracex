import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { createApiClient } from "../../modules/authentication/api";
import { AppProviders, createQueryClient } from "../providers/providers";
import { RequireSession } from "../../modules/authentication/session";
import { CommandPalette } from "./CommandPalette";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const projects = {
  items: [
    { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" },
    { id: "p2", name: "Beta", state: "active", created_at: "2026-01-02T00:00:00Z" },
  ],
  next_cursor: null,
};

/** The palette as the shell mounts it: it opens and closes through the same handler. */
function Harness() {
  const [open, setOpen] = useState(true);
  return (
    <>
      <CommandPalette open={open} onOpenChange={setOpen} />
      <Here />
    </>
  );
}

/** Where the palette sent the reader, so a test can say "Enter opened the finding" without a second screen. */
function Here() {
  const { pathname, search } = useLocation();
  return <p>{`at ${pathname}${search}`}</p>;
}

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
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<RequireSession />}>
            <Route path="*" element={<Harness />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>,
  );
}

describe("command palette (B1)", () => {
  it("exposes the combobox contract and moves the active option with the arrow keys", async () => {
    setup("/", { "GET /v1/projects": json(200, projects) });

    const box = await screen.findByRole("combobox", { name: "Search TraceX", hidden: true });
    expect(box).toHaveAttribute("aria-expanded", "true");
    expect(box).toHaveAttribute("aria-autocomplete", "list");

    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "palette-project-p1"));

    fireEvent.keyDown(box, { key: "ArrowDown" });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "palette-project-p2"));

    fireEvent.keyDown(box, { key: "ArrowUp" });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "palette-project-p1"));

    fireEvent.change(box, { target: { value: "bet" } });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "palette-project-p2"));
  });

  it("groups the project's reviews, findings, files and checks, and opens one with Enter", async () => {
    setup("/projects/p1/overview", {
      "GET /v1/projects": json(200, projects),
      "GET /v1/projects/p1/scans": json(200, {
        items: [{ scan_id: "s2", state: "completed", message: "", ended_at: "2026-12-02T09:00:00Z" }],
        next_cursor: null,
      }),
      "GET /v1/projects/p1/scans/s2/findings": json(200, {
        items: [{ finding_id: "f1", weakness_id: "WK-014", priority: "P1", severity: "high" }],
        next_cursor: null,
      }),
      "GET /v1/projects/p1/scans/s2/report": json(200, { artifact_version_id: "av1", coverage: { counts: {}, records: [] }, findings: [] }),
      "GET /v1/projects/p1/artifacts/av1/inventory": json(200, {
        artifact_version_id: "av1",
        exclusions: [],
        items: [{ digest: "d1", eligible_capabilities: ["CAP-WK-014-express-session"], language: "js", parse_state: "parsed", path: "src/session.js" }],
        next_cursor: null,
        snapshot: null,
      }),
    });

    // Every group the plan names is searched: the project, its review, and what that review read and ran.
    await screen.findByRole("option", { name: /Session cookie without the HttpOnly attribute/, hidden: true });
    expect(screen.getByRole("group", { name: "Projects", hidden: true })).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Reviews", hidden: true })).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: "Files", hidden: true })).toBeInTheDocument();
    expect(await screen.findByRole("group", { name: "Checks", hidden: true })).toBeInTheDocument();
    expect(await screen.findByRole("option", { name: /src\/session\.js/, hidden: true })).toBeInTheDocument();

    const box = screen.getByRole("combobox", { name: "Search TraceX", hidden: true });
    fireEvent.change(box, { target: { value: "httponly" } });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "palette-finding-f1"));
    fireEvent.keyDown(box, { key: "Enter" });

    // The finding is opened in the review it belongs to, so the screen behind it cannot drift onto another one.
    await waitFor(() => expect(screen.getByText("at /projects/p1/findings/f1?review=s2")).toBeInTheDocument());
  });

  it("closes on Escape without going anywhere", async () => {
    setup("/", { "GET /v1/projects": json(200, projects) });
    const box = await screen.findByRole("combobox", { name: "Search TraceX", hidden: true });
    fireEvent.keyDown(box, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Search TraceX", hidden: true })).toBeNull());
    expect(screen.getByText("at /")).toBeInTheDocument();
  });
});
