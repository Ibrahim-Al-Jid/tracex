// 3-F07: the panel's states. The list is keyed on the policy's asset, which the flow creates on the first store, so the
// empty case has two shapes - no asset yet, and an asset with no versions - and both are asserted here.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PoliciesPanel } from "./PoliciesPanel";

// `vi.mock` is hoisted to the top of the module, so the value the factory closes over has to be hoisted with it. Called
// from inside a helper it is a mock defined outside the module's top level scope, which vitest reports as a file-level
// failure even when every test in the file passes.
const clientRef = vi.hoisted(() => ({ current: null as unknown }));
vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => clientRef.current }));
vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));

// The ref is hoisted, so it outlives a single test: without a reset, a test that forgot to set a client would assert
// against the previous test's, which is the isolation the closure used to give for free.
beforeEach(() => { clientRef.current = null; });


function api(handlers: { asset?: unknown; versions?: unknown } = {}) {
  const get = vi.fn((path: string) => {
    if (path.includes("/policies")) return Promise.resolve(handlers.versions ?? { items: [], next_cursor: null });
    return Promise.resolve(handlers.asset ?? { items: [], next_cursor: null });
  });
  return { get, request: vi.fn(), postDocument: vi.fn(), sessionSignal: undefined } as never;
}

function shown(client: unknown) {
  clientRef.current = client;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><PoliciesPanel projectId="p1" /></QueryClientProvider>);
}

describe("PoliciesPanel", () => {
  it("finds the policy after 50 assets and pages past its first 50 versions", async () => {
    const get = vi.fn(async (path: string) => {
      if (path.endsWith("/assets")) {
        return { items: Array.from({ length: 50 }, (_, i) => ({ id: String(i), kind: "source" })), next_cursor: "more+assets" };
      }
      if (path.endsWith("/assets?cursor=more%2Bassets")) {
        return { items: [{ id: "p51", identifier: "internal-policy", kind: "policy" }], next_cursor: null };
      }
      if (path.endsWith("/p51/policies")) {
        return { items: Array.from({ length: 50 }, (_, i) => ({ id: String(i), label: `old ${i}` })), next_cursor: "more+versions" };
      }
      if (path.endsWith("/p51/policies?cursor=more%2Bversions")) {
        return { items: [{ id: "last", label: "version 51" }], next_cursor: null };
      }
      throw new Error(`Unexpected page ${path}`);
    });
    const request = vi.fn();
    shown({ get, request });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Load more versions" }));
    expect(await screen.findByText("version 51")).toBeInTheDocument();
    expect(screen.getByText("old 0")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load more versions" })).toBeNull();
    expect(request).not.toHaveBeenCalled();
  });

  it("says a policy has no version yet when the project holds no policy asset", async () => {
    shown(api());
    expect(await screen.findByText("No versions yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Store this version" })).toBeDisabled();
  });

  it("lists the versions of a policy that exists, by label and stored date", async () => {
    const client = api({
      asset: { items: [{ id: "a1", identifier: "internal-policy", kind: "policy", exposure: "unknown",
                         criticality: "unknown" }], next_cursor: null },
      versions: { items: [{ id: "v1", label: "baseline", created_at: "2026-12-20T09:00:00Z" }], next_cursor: null },
    });
    shown(client);
    expect(await screen.findByText("baseline")).toBeInTheDocument();
    expect(screen.getByText("20 Dec 2026")).toBeInTheDocument();
  });

  it("asks for a document before it will store anything", async () => {
    const client = api();
    shown(client);
    const user = userEvent.setup();
    await user.clear(await screen.findByLabelText("Which policy this belongs to"));
    await user.type(screen.getByLabelText("Which policy this belongs to"), "internal-policy");
    await user.type(screen.getByLabelText("What this version is called"), "baseline");
    expect(screen.getByRole("button", { name: "Store this version" })).toBeDisabled();
    expect((client as { postDocument: () => void }).postDocument).not.toHaveBeenCalled();
  });
});
