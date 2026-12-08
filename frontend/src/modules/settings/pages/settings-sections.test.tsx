import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

/**
 * The settings screens each have their own address, and the bare address lands on one of them rather than on a screen
 * with nothing on it. The appearance section says the one thing that is true only of it: the choice is this device's.
 */
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

function setup(path: string) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    if (key === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
    if (key.startsWith("GET /v1/model-connections")) return json(200, { items: [] });
    if (key === "GET /v1/account/code-sharing") return json(200, { share_code_with_models: false });
    if (key.startsWith("GET /v1/")) return json(200, { items: [], next_cursor: null });
    throw new Error(`unexpected request ${key}`);
  });
  const router = createTestRouter(path);
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { router };
}

describe("the settings screens", () => {
  it("give each section its own address", async () => {
    const { router } = setup("/settings/appearance");
    expect(await screen.findByRole("heading", { name: "Appearance" })).toBeInTheDocument();

    await router.navigate("/settings/code-sharing");
    expect(await screen.findByRole("heading", { name: /code sharing/i })).toBeInTheDocument();

    await router.navigate("/settings/models");
    expect(await screen.findByRole("heading", { name: /model/i })).toBeInTheDocument();
  });

  it("land the bare address on a section rather than on an empty screen", async () => {
    const { router } = setup("/settings");
    expect(await screen.findByRole("heading", { name: /model/i })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/settings/models");
  });

  it("say the appearance choice belongs to this device, and offer the three choices", async () => {
    setup("/settings/appearance");
    expect(await screen.findByRole("heading", { name: "Appearance" })).toBeInTheDocument();
    expect(screen.getByText(/kept on this device only/i)).toBeInTheDocument();

    const group = screen.getByRole("group", { name: "Appearance" });
    expect(within(group).getAllByRole("button")).toHaveLength(3);
    expect(within(group).getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "true");
  });

  it("apply the choice the reader makes here, and keep it for the next visit", async () => {
    setup("/settings/appearance");
    await screen.findByRole("heading", { name: "Appearance" });
    const group = screen.getByRole("group", { name: "Appearance" });

    await userEvent.click(within(group).getByRole("button", { name: "Light" }));

    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem("tracex-theme")).toBe("light");
    expect(within(group).getByRole("button", { name: "Light" })).toHaveAttribute("aria-pressed", "true");
    expect(within(group).getByRole("button", { name: "System" })).toHaveAttribute("aria-pressed", "false");
  });
});
