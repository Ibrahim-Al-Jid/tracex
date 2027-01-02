import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../shared/api/errors";
import { SafeDisplayError } from "../../shared/utilities/errors";
import { RouteError } from "./RouteError";

/**
 * The route's own answer to a screen that threw. Two things matter to a reader: the page says what happened without
 * promising a workspace that is gone, and the server's reference is printed only when the server gave one. A runtime
 * string that carries a module path is logged, never shown.
 */

const Boom = ({ error }: { error: unknown }) => {
  throw error;
};

function renderAt(error: unknown, shellKept = true) {
  const router = createMemoryRouter(
    [
      {
        path: "/",
        element: <Boom error={error} />,
        errorElement: <RouteError shellKept={shellKept} />,
      },
    ],
    { initialEntries: ["/"] },
  );
  return render(<RouterProvider router={router} />);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the route error screen", () => {
  it("keeps the workspace in its words when the shell survived, and offers a reload", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    renderAt(new SafeDisplayError("The report could not be read."));

    expect(await screen.findByRole("heading", { name: "This screen could not be shown" })).toBeTruthy();
    expect(screen.getByText("The report could not be read.")).toBeTruthy();
    // No reference on the screen when the failure carried none.
    expect(screen.queryByText(/^Reference/)).toBeNull();

    const reload = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, reload }, writable: true });
    await userEvent.click(screen.getByRole("button", { name: "Reload the page" }));
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("does not promise the workspace when the shell went down with the page", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    renderAt(new SafeDisplayError("The page could not be opened."), false);

    expect(await screen.findByRole("heading", { name: "TraceX could not open this page" })).toBeTruthy();
    expect(screen.getByText(/the workspace around it did not either/i)).toBeTruthy();
  });

  it("prints the server's reference when the failure came from the API", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    renderAt(new ApiError(500, "internal", "The server could not finish that.", "req-42", false));

    expect(await screen.findByText("The server could not finish that.")).toBeTruthy();
    expect(screen.getByText("req-42")).toBeTruthy();
  });

  it("logs a runtime failure and shows the general line instead of its text", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    renderAt(new TypeError("Failed to fetch dynamically imported module http://host/assets/x.js"));

    expect(await screen.findByText("This part of the page could not be shown.")).toBeTruthy();
    expect(screen.queryByText(/dynamically imported/)).toBeNull();
    expect(logged).toHaveBeenCalled();
  });
});
