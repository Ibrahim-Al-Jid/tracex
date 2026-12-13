import { QueryClient } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { statSync } from "node:fs";
import { join } from "node:path";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

/** The landing page is public and requests nothing until the visitor signs in or registers. */
function setup(path = "/") {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    throw new Error(`unexpected request ${init.method} ${url}`);
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={createTestRouter(path)} /></AppProviders>);
  return { f };
}

describe("landing page", () => {
  it("leads with the outcome, then what can be reviewed, what it does not do, and what happens to the code", () => {
    setup();
    expect(screen.getByRole("heading", { level: 1, name: /Find security risks.*See the evidence/ })).toBeInTheDocument();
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
    expect(within(main).getByText(/Projects are private/)).toBeInTheDocument();
  });

  it("links to dedicated authentication pages", () => {
    setup();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
    expect(screen.getByRole("link", { name: "Get started" })).toHaveAttribute("href", "/login?mode=register");
    expect(screen.queryByRole("form", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("uses the decorative hero artwork with the review links", () => {
    setup();
    const main = screen.getByRole("main");
    const art = main.querySelector(".landing-hero-art");
    expect(art).toHaveAttribute("src", "/images/neon-earth-sprint.webp");
    expect(art).toHaveAttribute("alt", "");
    expect(art?.parentElement).toHaveClass("landing-hero");
    expect(art?.nextElementSibling).toHaveClass("landing-hero-content");
    expect(main.querySelector(".landing-hero canvas")).toBeNull();
    expect(within(main).queryByRole("button", { name: /pause|play animation/i })).not.toBeInTheDocument();
    expect(within(main).getByRole("link", { name: "Start a review" })).toHaveAttribute("href", "/login");
    expect(within(main).getByRole("link", { name: "Explore TraceX" })).toHaveAttribute("href", "#how-it-works");
    expect(within(main).getByRole("link", { name: /Source analysis/ })).toHaveAttribute("href", "#source-rules");
    expect(within(main).getByRole("link", { name: /Dependency checks/ })).toHaveAttribute("href", "#dependencies");
    expect(within(main).getByRole("link", { name: /Evidence-backed findings/ })).toHaveAttribute("href", "#limits-h");
  });

  it("ships the hero artwork as a sized-down asset rather than the poster it was drawn as", () => {
    // The hero was a 1.9 MB PNG behind a decorative layer, and it was the largest thing the landing page transferred:
    // it set the largest contentful paint on every visit, most of them over a connection that is not a desktop's. The
    // budget is what makes a smaller asset a property of the page rather than a one-off edit: putting the poster back
    // fails here, before it reaches a measurement.
    setup();
    const art = screen.getByRole("main").querySelector(".landing-hero-art") as HTMLImageElement;
    const candidates = [art.getAttribute("src") ?? "", ...(art.getAttribute("srcset") ?? "").split(",")]
      .map((candidate) => candidate.trim().split(/\s+/)[0] ?? "")
      .filter(Boolean);
    expect(candidates.length).toBeGreaterThan(1);
    for (const candidate of candidates) {
      expect(candidate).toMatch(/^\/images\/.*\.webp$/);
      const bytes = statSync(join(process.cwd(), "public", candidate)).size;
      expect(bytes, `${candidate} is ${Math.round(bytes / 1024)} KB`).toBeLessThan(250 * 1024);
    }
  });
});
