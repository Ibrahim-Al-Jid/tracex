import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";
import { json } from "../../testing/http";

/**
 * The account menu in the rail: who you are signed in as, the way to the two screens that belong to the account, and
 * the theme, without leaving the screen you are on. It is the only place the account id is visible.
 */
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };

function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    if (key === "GET /v1/session") return json(200, { account_id: "acc-77", csrf_token: "tok" });
    if (key === "GET /v1/account") return json(200, { id: "acc-77", name: "Rana", username: "rana.dev", email: "rana@example.test" });
    if (key === "GET /v1/projects") return json(200, { items: [project], next_cursor: null });
    if (key.startsWith("GET /v1/")) return json(200, { items: [], next_cursor: null });
    throw new Error(`unexpected request ${key}`);
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects")} />
    </AppProviders>,
  );
}

const accountButton = async () => {
  await screen.findByRole("heading", { name: /^Welcome/ });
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
    const username = await within(menu).findByText("rana.dev");
    expect(username.nextElementSibling).toHaveTextContent("rana@example.test");
    expect(within(menu).queryByText("Rana", { exact: true })).toBeNull();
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
    expect(screen.getByRole("heading", { name: /^Welcome/ })).toBeInTheDocument();
  });

  it("closes when the reader clicks away from it", async () => {
    setup();
    await userEvent.click(await accountButton());
    expect(screen.getByRole("menu")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("heading", { name: /^Welcome/ }));

    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
  });

  it("provides Settings in both navigation and the account menu", async () => {
    setup();
    await accountButton();
    // The rail link is the account's settings; the visible label stays short, the name says whose.
    expect(within(screen.getByRole("navigation", { name: "Primary" })).getByRole("link", { name: "Account settings" })).toHaveAttribute("href", "/settings");
    await userEvent.click(await accountButton());
    expect(screen.getByRole("menuitem", { name: "Settings" })).toBeInTheDocument();
  });
});
