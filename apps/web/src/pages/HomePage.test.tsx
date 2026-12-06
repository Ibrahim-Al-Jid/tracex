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
    expect(screen.getByRole("heading", { level: 1, name: /Hunt the unseen.*Secure your code/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What you can review" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Review coverage" })).toBeInTheDocument();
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
    expect(within(main).getByText(/Upload a ZIP up to 50 MiB/)).toBeInTheDocument();
    expect(within(main).getByText(/specific commit through a read-only GitHub installation/)).toBeInTheDocument();
    expect(within(main).getByText(/Express, Flask and Django/)).toBeInTheDocument();
    expect(within(main).getByText(/pinned npm and PyPI package versions/)).toBeInTheDocument();
  });

  it("keeps the limits and the privacy promises on the page", () => {
    setup();
    const main = screen.getByRole("main");
    expect(within(main).getByText(/reads a snapshot without running your code/)).toBeInTheDocument();
    expect(within(main).getByText(/Code sharing is off by default/)).toBeInTheDocument();
    expect(within(main).getByText(/48-hour restore window/)).toBeInTheDocument();
  });

  it("links to dedicated authentication pages", () => {
    setup();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Get started" })).toHaveAttribute("href", "/login?mode=register");
    expect(screen.queryByRole("form", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("renders the hero as an image with real navigation and no embedded player", () => {
    setup();
    const main = screen.getByRole("main");
    expect(main.querySelector('img[src="/images/trace-reference.webp"]')).toHaveAttribute("alt", "");
    expect(main.querySelector("video, iframe")).toBeNull();
    expect(within(main).getByRole("link", { name: "Start a review" })).toHaveAttribute("href", "/login");
    expect(within(main).getByRole("link", { name: "Explore TraceX" })).toHaveAttribute("href", "#how-it-works");
  });
});
