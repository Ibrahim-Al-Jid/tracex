import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "./api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";
import { json } from "../../testing/http";

const signedOut = json(401, { code: "unauthenticated", message: "Sign in required." });

function setup(handlers: Record<string, Response | ((init: RequestInit) => Response)> = {}) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" ? signedOut.clone() : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const router = createTestRouter("/login");
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { calls, router };
}

const click = async (name: string) => userEvent.click(await screen.findByRole("button", { name }));

describe("sign-in panel, the cases B5 and B6 left out (B7)", () => {
  it("sends a username through the login request", async () => {
    let body: unknown;
    setup({ "POST /auth/login": (init) => {
      body = JSON.parse(init.body as string);
      return json(401, { code: "unauthenticated", message: "Credentials are incorrect.", request_id: "r-user" });
    } });
    await userEvent.type(await screen.findByLabelText("Username or email"), "ann.dev");
    await userEvent.type(screen.getByLabelText("Password"), "sample password");
    await click("Sign in");
    await screen.findByText(/Credentials are incorrect/);
    expect(body).toEqual({ identifier: "ann.dev", password: "sample password" });
  });

  it("marks the empty fields invalid and announces each message once", async () => {
    setup();
    await click("Sign in");
    expect(await screen.findByLabelText("Username or email")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getAllByRole("alert").map((a) => a.textContent)).toEqual(["Enter your username or email.", "Enter your password."]);
  });

  it("does not hold a short password against sign-in, only against registration", async () => {
    const { router } = setup({
      "POST /auth/login": json(401, { code: "unauthenticated", message: "Email or password is incorrect.", request_id: "r1" }),
    });
    await userEvent.type(await screen.findByLabelText("Username or email"), "ann@example.test");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await click("Sign in");
    expect(await screen.findByText(/incorrect/)).toBeInTheDocument();
    expect(screen.queryByText("Use at least 12 characters.")).not.toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
  });

  it("refuses a password of 129 characters on registration and accepts 128", async () => {
    const { calls } = setup({ "POST /auth/register": json(409, { code: "conflict", message: "That email is taken.", request_id: "r2" }) });
    await click("Create an account");
    await userEvent.type(await screen.findByLabelText("Email"), "new@example.test");
    await userEvent.type(screen.getByLabelText("Username"), "new.user");
    await userEvent.click(screen.getByLabelText("Password"));
    await userEvent.paste("p".repeat(129));
    await click("Create account");
    expect(await screen.findByText("Use at most 128 characters.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
    await userEvent.clear(screen.getByLabelText("Password"));
    await userEvent.paste("p".repeat(128));
    await click("Create account");
    expect(await screen.findByText("That email is taken. (ref r2)")).toBeInTheDocument();
    expect(calls.filter((c) => c === "POST /auth/login")).toHaveLength(0);
  });

  it("registers with one request, because the account and its session are made together (TX-097)", async () => {
    // Sign-up used to be two calls: register, then sign-in for the cookie. A failure in the second left an account
    // nobody could enter, and a second press of Create account answered that the email was taken.
    const { calls } = setup({ "POST /auth/register": json(201, { account_id: "acc-9" }) });
    await click("Create an account");
    await userEvent.type(await screen.findByLabelText("Email"), "new@example.test");
    await userEvent.type(screen.getByLabelText("Username"), "new.user");
    await userEvent.type(screen.getByLabelText("Password"), "a long enough password");
    await click("Create account");
    await waitFor(() => expect(calls).toContain("POST /auth/register"));
    expect(calls.filter((c) => c === "POST /auth/login")).toHaveLength(0);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("drops the notice and the other mode's fields when the person switches mode", async () => {
    setup({ "POST /auth/password-reset/request": json(202, { status: "accepted" }) });
    await click("Forgot password");
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    await userEvent.type(await screen.findByLabelText("Email"), "ann@example.test");
    await click("Reset password");
    await screen.findByRole("status");
    await click("Back to sign in");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("drops a validation error when the person switches mode", async () => {
    setup();
    await click("Sign in");
    await screen.findByText("Enter your username or email.");
    await click("Create an account");
    expect(screen.queryByText("Enter your username or email.")).not.toBeInTheDocument();
  });

  it("asks for a valid email before a reset request is sent", async () => {
    const { calls } = setup();
    await click("Forgot password");
    await userEvent.type(await screen.findByLabelText("Email"), "not-an-email");
    await click("Reset password");
    expect(await screen.findByText("Enter a valid email.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("sets autocomplete so a password manager offers the right thing in each mode", async () => {
    setup();
    expect(await screen.findByLabelText("Password")).toHaveAttribute("autocomplete", "current-password");
    expect(screen.getByLabelText("Username or email")).toHaveAttribute("autocomplete", "username");
    await click("Create an account");
    expect(screen.getByLabelText("Password")).toHaveAttribute("autocomplete", "new-password");
  });

  it("shows the server's refusal of a reset request", async () => {
    setup({ "POST /auth/password-reset/request": json(429, { code: "rate_limited", message: "Too many requests. Try again later.", request_id: "r9" }) });
    await click("Forgot password");
    await userEvent.type(await screen.findByLabelText("Email"), "ann@example.test");
    await click("Reset password");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Too many requests. Try again later. (ref r9)"));
  });
});
