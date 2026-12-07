import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router.eager";

/**
 * The account menu in the rail: who you are signed in as, the way to the two screens that belong to the account, and
 * the theme, without leaving the screen you are on. It is the only place the account id is visible.
 */
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    if (key === "GET /v1/session") return json(200, { account_id: "acc-77", csrf_token: "tok" });
    if (key === "GET /v1/projects") return json(200, { items: [project], next_cursor: null });
    if (key.startsWith("GET /v1/")) return json(200, { items: [], next_cursor: null });
    throw new Error(`unexpected request ${key}`);
  });
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects")} />
    </AppProviders>,
  );
}

const accountButton = async () => {
  await screen.findByRole("heading", { name: "Projects" });
  return screen.getByRole("button", { name: "Account" });
};

describe("the account menu", () => {
  it("is closed until it is opened, and then says which account is signed in", async () => {
    setup();
    const button = await accountButton();
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("menu")).toBeNull();

    await userEvent.click(button);

    expect(button).toHaveAttribute("aria-expanded", "true");
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("acc-77")).toBeInTheDocument();
  });

  it("offers the account's own screens as links that go where they say", async () => {
    setup();
    await userEvent.click(await accountButton());
    const menu = screen.getByRole("menu");

    // The items are menu items rather than links, so a screen reader hears them as one list of choices.
    expect(within(menu).getByRole("menuitem", { name: "Profile" })).toHaveAttribute("href", "/profile");
    expect(within(menu).getByRole("menuitem", { name: "Settings" })).toHaveAttribute("href", "/settings");
    expect(within(menu).getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
  });

  it("closes on Escape and leaves the reader where they were", async () => {
    setup();
    const button = await accountButton();
    await userEvent.click(button);
    expect(screen.getByRole("menu")).toBeInTheDocument();

    await userEvent.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("heading", { name: "Projects" })).toBeInTheDocument();
  });

  it("closes when the reader clicks away from it", async () => {
    setup();
    await userEvent.click(await accountButton());
    expect(screen.getByRole("menu")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("heading", { name: "Projects" }));

    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
  });

  it("switches the theme from the menu, and the choice is kept on this device", async () => {
    setup();
    await userEvent.click(await accountButton());
    const menu = screen.getByRole("menu");

    await userEvent.click(within(menu).getByRole("button", { name: "Dark" }));

    expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
    expect(window.localStorage.getItem("tracex-theme")).toBe("dark");
    expect(within(menu).getByRole("button", { name: "Dark" })).toHaveAttribute("aria-pressed", "true");
    expect(within(menu).getByRole("button", { name: "Light" })).toHaveAttribute("aria-pressed", "false");
  });
});
