// 3-F05: the three kinds the screen offers, the disabled create, and the refusal path. `policy` is deliberately absent -
// a policy asset is created by the policy flow, not here - and that absence is asserted rather than left to a comment.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NewAssetPanel } from "./NewAssetPanel";

// `vi.mock` is hoisted to the top of the module, so the value the factory closes over has to be hoisted with it. Called
// from inside a helper it is a mock defined outside the module's top level scope, which vitest reports as a file-level
// failure even when every test in the file passes.
const clientRef = vi.hoisted(() => ({ current: null as unknown }));
vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => clientRef.current }));
vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));

// The ref is hoisted, so it outlives a single test: without a reset, a test that forgot to set a client would assert
// against the previous test's, which is the isolation the closure used to give for free.
beforeEach(() => { clientRef.current = null; });


function client() {
  const request = vi.fn(() => Promise.resolve({ id: "a1", identifier: "https://api.example/openapi.json",
                                                kind: "openapi", exposure: "unknown", criticality: "unknown" }));
  return { request, get: vi.fn(), sessionSignal: undefined } as never;
}

function shown(api: unknown) {
  clientRef.current = api;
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
