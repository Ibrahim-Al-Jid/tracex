// 3-F01: the contract flow creates the openapi asset itself. The test pins the two things that make it a flow rather than
// a link elsewhere - the create is kind openapi, and a successful create moves the reader to that asset's contract
// address so the upload continues there.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { CreateContractAsset } from "./CreateContractAsset";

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
  vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => api }));
  vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));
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
