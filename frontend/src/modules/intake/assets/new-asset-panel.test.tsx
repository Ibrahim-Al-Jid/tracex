// 3-F05: the three kinds the screen offers, the disabled create, and the refusal path. `policy` is deliberately absent -
// a policy asset is created by the policy flow, not here - and that absence is asserted rather than left to a comment.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { NewAssetPanel } from "./NewAssetPanel";

function client() {
  const request = vi.fn(() => Promise.resolve({ id: "a1", identifier: "https://api.example/openapi.json",
                                                kind: "openapi", exposure: "unknown", criticality: "unknown" }));
  return { request, get: vi.fn(), sessionSignal: undefined } as never;
}

function shown(api: unknown) {
  vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => api }));
  vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}><NewAssetPanel projectId="p1" /></QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("NewAssetPanel", () => {
  it("offers three kinds and never policy", async () => {
    shown(client());
    const options = Array.from((await screen.findByLabelText("What kind of thing it is")).querySelectorAll("option"))
      .map((option) => option.getAttribute("value"));
    expect(options).toEqual(["source", "url", "openapi"]);
  });

  it("will not create an asset without a name", async () => {
    const api = client();
    shown(api);
    expect(await screen.findByRole("button", { name: "Create the asset" })).toBeDisabled();
    expect((api as { request: () => void }).request).not.toHaveBeenCalled();
  });

  it("creates the kind the reader chose and points at the next screen for a contract", async () => {
    const api = client();
    shown(api);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("What it is called"), "https://api.example/openapi.json");
    await user.selectOptions(screen.getByLabelText("What kind of thing it is"), "openapi");
    await user.click(screen.getByRole("button", { name: "Create the asset" }));
    expect((api as { request: (...args: unknown[]) => unknown }).request).toHaveBeenCalledWith(
      "POST", "/v1/projects/p1/assets",
      { identifier: "https://api.example/openapi.json", kind: "openapi" });
    expect(await screen.findByRole("link", { name: "Store its contract document" })).toHaveAttribute(
      "href", "/projects/p1/assets/a1/contract");
  });
});
