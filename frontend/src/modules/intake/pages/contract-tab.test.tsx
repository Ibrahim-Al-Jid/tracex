import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { accountBody, json } from "../../../testing/http";

/**
 * 3-F01: the Contract tab is a way in, not a second implementation.
 *
 * The contract screen's create-the-asset form mounts only for an address naming an asset that does not exist, so the
 * only address a reader can reach that flow from is this tab. These tests pin the two things that makes true: the tab
 * is in the Input tabs in the order the screens declare, and naming an asset in it creates an openapi asset and carries
 * the reader to that asset's contract address, where the upload already lives.
 *
 * It is also here because this component had no test of its own at all: the unit suite is the step that runs the
 * coverage floors, and in every earlier run on this branch it never started, because the typecheck ahead of it failed
 * first. A component that no test renders is a component whose coverage is zero while the floor that measures it has
 * not yet had the chance to say so.
 */
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T00:00:00Z" };

function setup() {
  const calls: string[] = [];
  const handlers: Record<string, Response> = {
    "GET /v1/account": json(200, accountBody()),
    "GET /v1/model-connections": json(200, { items: [] }),
    "GET /v1/projects/p1": json(200, project),
    "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "POST /v1/projects/p1/assets": json(201, { id: "a9", identifier: "pets.json", kind: "openapi" }),
  };
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const handler = key === "GET /v1/session" && handlers[key] === undefined
      ? json(200, { account_id: "acc-1", csrf_token: "tok" })
      : handlers[key];
    if (handler !== undefined) return handler.clone();
    // A GET the address the flow lands on happens to make is not this test's subject; a write it did not plan is.
    if (init.method === "GET") return json(200, { items: [], next_cursor: null });
    throw new Error(`unexpected request ${key}`);
  });
  const router = createTestRouter("/projects/p1/intake/contract");
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { calls, router };
}

describe("the Contract tab", () => {
  it("sits in the Input tabs, in the order the screens declare", async () => {
    setup();
    const tabs = await screen.findByRole("navigation", { name: "Input types" });
    const labels = Array.from(tabs.querySelectorAll("a")).map((link) => link.textContent);
    expect(labels).toEqual([
      "Source code", "GitHub repositories", "Contract", "Observations", "Policies", "Artifact links",
    ]);
    // Each tab carries the id its key gives it, which is how a journey selects one without matching a label.
    expect(tabs.querySelector('[data-testid="intake-tab-contract"]')).not.toBeNull();
  });

  it("creates the openapi asset and opens the address its document is stored at", async () => {
    const { calls, router } = setup();
    expect(await screen.findByRole("heading", { name: "Store an OpenAPI contract" })).toBeInTheDocument();

    await userEvent.type(await screen.findByLabelText("What the asset is called"), "pets.json");
    await userEvent.click(screen.getByRole("button", { name: "Create the asset" }));

    await waitFor(() => expect(calls).toContain("POST /v1/projects/p1/assets"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/p1/assets/a9/contract"));
  });
});
