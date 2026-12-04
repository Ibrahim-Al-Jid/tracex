import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { RequireSession } from "../auth/session";
import { ProjectSwitcher } from "./ProjectSwitcher";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

const projects = {
  items: [
    { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" },
    { id: "p2", name: "Beta", state: "active", created_at: "2026-01-02T00:00:00Z" },
  ],
  next_cursor: null,
};

function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    if (`${init.method} ${url}` === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
    if (`${init.method} ${url}` === "GET /v1/projects") return json(200, projects);
    throw new Error(`unexpected request ${init.method} ${url}`);
  });
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route element={<RequireSession />}>
            <Route index element={<ProjectSwitcher open onOpenChange={() => {}} />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AppProviders>,
  );
}

describe("project switcher (B1)", () => {
  it("exposes the combobox contract and moves the active option with the arrow keys", async () => {
    setup();
    const box = await screen.findByRole("combobox", { name: "Find a project", hidden: true });
    expect(box).toHaveAttribute("aria-expanded", "true");
    expect(box).toHaveAttribute("aria-autocomplete", "list");

    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "switcher-p1"));

    fireEvent.keyDown(box, { key: "ArrowDown" });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "switcher-p2"));

    fireEvent.keyDown(box, { key: "ArrowUp" });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "switcher-p1"));

    fireEvent.change(box, { target: { value: "bet" } });
    await waitFor(() => expect(box).toHaveAttribute("aria-activedescendant", "switcher-p2"));
  });
});
