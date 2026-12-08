import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../shared/api/client";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

/** The public reset screen needs no session, so a test only answers the confirm call it makes. */
function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const bodies: unknown[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    if (init.body !== undefined) bodies.push(JSON.parse(String(init.body)));
    const h = handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls, bodies, router };
}

const PASSWORD = "a long enough password";

describe("reset confirm", () => {
  it("sets the password the link names and offers sign-in afterwards", async () => {
    const { calls, bodies } = setup("/reset/confirm?token=tok-1", {
      "POST /auth/password-reset/confirm": json(204, null),
    });
    await userEvent.type(screen.getByLabelText("New password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Set new password" }));

    await waitFor(() => expect(screen.getByRole("heading", { name: "Password changed" })).toHaveFocus());
    expect(calls).toContain("POST /auth/password-reset/confirm");
    expect(bodies).toEqual([{ token: "tok-1", new_password: PASSWORD }]);
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
  });

  it("says an expired token was refused and offers a new link", async () => {
    setup("/reset/confirm?token=used", {
      "POST /auth/password-reset/confirm": json(400, {
        code: "invalid_reset_token",
        message: "Reset token is invalid or expired.",
      }),
    });
    await userEvent.type(screen.getByLabelText("New password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Set new password" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("invalid or has expired");
    expect(alert.textContent).toContain("Request a new reset link");
    expect(screen.queryByRole("heading", { name: "Password changed" })).not.toBeInTheDocument();
  });

  it("refuses a short password before it reaches the API", async () => {
    const { calls } = setup("/reset/confirm?token=tok-1", {});
    await userEvent.type(screen.getByLabelText("New password"), "too short");
    await userEvent.click(screen.getByRole("button", { name: "Set new password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Use at least 12 characters.");
    expect(calls).toEqual([]);
  });

  it("says the link is incomplete when the address carries no token", () => {
    const { calls } = setup("/reset/confirm", {});
    expect(screen.getByRole("heading", { name: "Reset link is incomplete" })).toBeInTheDocument();
    expect(screen.getByRole("alert").textContent).toContain("no reset token");
    expect(screen.queryByLabelText("New password")).not.toBeInTheDocument();
    expect(calls).toEqual([]);
  });

  it("keeps the server's own words when the policy refuses the password", async () => {
    setup("/reset/confirm?token=tok-1", {
      "POST /auth/password-reset/confirm": json(422, {
        code: "weak_password",
        message: "Password must be 12 to 128 characters.",
      }),
    });
    await userEvent.type(screen.getByLabelText("New password"), PASSWORD);
    await userEvent.click(screen.getByRole("button", { name: "Set new password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Password must be 12 to 128 characters.");
  });
});
