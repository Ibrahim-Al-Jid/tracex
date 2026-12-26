// 3-F01: the contract flow creates the openapi asset itself. The test pins the two things that make it a flow rather than
// a link elsewhere - the create is kind openapi, and a successful create moves the reader to that asset's contract
// address so the upload continues there.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CreateContractAsset } from "./CreateContractAsset";

// `vi.mock` is hoisted to the top of the module, so the value the factory closes over has to be hoisted with it. Called
// from inside a helper it is a mock defined outside the module's top level scope, which vitest reports as a file-level
// failure even when every test in the file passes.
const clientRef = vi.hoisted(() => ({ current: null as unknown }));
vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => clientRef.current }));
vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));

// The ref is hoisted, so it outlives a single test: without a reset, a test that forgot to set a client would assert
// against the previous test's, which is the isolation the closure used to give for free.
beforeEach(() => { clientRef.current = null; });


const created = { id: "new-asset-1", identifier: "https://api.example/openapi.json", kind: "openapi",
                  exposure: "unknown", criticality: "unknown" };

function Where() {
  const { pathname } = useLocation();
  return <p>at {pathname}</p>;
}

function client() {
  const request = vi.fn(() => Promise.resolve(created));
  return { request, get: vi.fn(), sessionSignal: undefined } as never;
}

function shown(api: unknown) {
  clientRef.current = api;
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false }, queries: { retry: false } } });
  return render(
    <MemoryRouter initialEntries={["/projects/p1/assets/missing/contract"]}>
      <QueryClientProvider client={qc}>
        <Routes>
          <Route path="/projects/:projectId/assets/:assetId/contract"
                 element={<><CreateContractAsset projectId="p1" /><Where /></>} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("CreateContractAsset", () => {
  it("will not create anything without a name", async () => {
    const api = client();
    shown(api);
    expect(await screen.findByRole("button", { name: "Create the asset" })).toBeDisabled();
    expect((api as { request: () => void }).request).not.toHaveBeenCalled();
  });

  it("creates an asset of kind openapi and continues at that asset's contract address", async () => {
    const api = client();
    shown(api);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("What the asset is called"), "https://api.example/openapi.json");
    await user.click(screen.getByRole("button", { name: "Create the asset" }));
    expect((api as { request: (...args: unknown[]) => unknown }).request).toHaveBeenCalledWith(
      "POST", "/v1/projects/p1/assets", { identifier: "https://api.example/openapi.json", kind: "openapi" });
    await waitFor(() =>
      expect(screen.getByText("at /projects/p1/assets/new-asset-1/contract")).toBeInTheDocument());
  });
});
