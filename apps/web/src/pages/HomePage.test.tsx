import { QueryClient } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../api/client";
import { AppProviders, createQueryClient } from "../app/providers";
import { createTestRouter } from "../app/router";

/** The landing page is public and requests nothing until the visitor signs in or registers. */
function setup(path = "/") {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    throw new Error(`unexpected request ${init.method} ${url}`);
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter(path)} /></AppProviders>);
  return { f };
}

describe("landing page", () => {
  it("leads with the outcome, then what can be reviewed, what it does not do, and what happens to the code", () => {
    setup();
    expect(screen.getByRole("heading", { level: 1, name: "Evidence-first security review of source code" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What you can review" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What it does not do" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Your code stays yours" })).toBeInTheDocument();
  });

  it("does not walk a newcomer through the engine, or name the internal milestone", () => {
    setup();
    // The stages are the report's business once there is a report; the way in is one scope line and a sign-in form.
    expect(screen.queryByRole("heading", { name: "How a review works" })).toBeNull();
    expect(screen.queryByText(/Phase 1/)).toBeNull();
  });

  it("names the inputs and the framework scope it actually supports", () => {
    setup();
    const main = screen.getByRole("main");
    expect(within(main).getByText(/ZIP archive of a JavaScript or TypeScript codebase/)).toBeInTheDocument();
    expect(within(main).getByText(/read-only installation, pinned to the commit you choose/)).toBeInTheDocument();
    expect(within(main).getByText(/Other frameworks are recorded as unsupported/)).toBeInTheDocument();
  });

  it("keeps the limits and the privacy promises on the page", () => {
    setup();
    const main = screen.getByRole("main");
    expect(within(main).getByText(/It does not run your code/)).toBeInTheDocument();
    expect(within(main).getByText(/Code sharing is off by default/)).toBeInTheDocument();
    expect(within(main).getByText(/48-hour restore window/)).toBeInTheDocument();
  });

  it("invites the visitor to sign in and keeps the form on the page", () => {
    setup();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "#sign-in");
    const signIn = screen.getByRole("region", { name: "Sign in" });
    expect(within(signIn).getByLabelText("Email")).toBeInTheDocument();
    expect(within(signIn).getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
