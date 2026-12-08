import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { RequireSession } from "../../authentication/session";
import { AssetDeclarations } from "./AssetDeclarations";

type Handler = (init: RequestInit) => Response | Promise<Response>;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });
const asset = { id: "a1", identifier: "acme-api.zip", kind: "archive", exposure: "unknown", criticality: "unknown" };
const PATCH = "PATCH /v1/projects/p1/assets/a1";

function setup(handlers: Record<string, Handler | Response>) {
  const calls: { key: string; init: RequestInit }[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push({ key, init });
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION : handlers[key.split("?")[0] ?? key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? await h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createMemoryRouter(
    [{ element: <RequireSession />, children: [{ path: "/", element: <AssetDeclarations projectId="p1" /> }] }],
    { initialEntries: ["/"] },
  );
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls };
}

const assets = { "GET /v1/projects/p1/assets": json(200, { items: [asset], next_cursor: null }) };

describe("asset declarations", () => {
  it("shows the chosen value while the write is still in flight", async () => {
    let release!: (r: Response) => void;
    const gate = new Promise<Response>((r) => {
      release = r;
    });
    setup({ ...assets, [PATCH]: () => gate });

    const select = (await screen.findByLabelText("Exposure")) as HTMLSelectElement;
    expect(select.value).toBe("unknown");
    fireEvent.change(select, { target: { value: "internet" } });

    // The reader sees what they chose immediately, not the saved value for the whole round trip.
    expect((screen.getByLabelText("Exposure") as HTMLSelectElement).value).toBe("internet");
    release(json(200, { ...asset, exposure: "internet" }));
    await waitFor(() => expect((screen.getByLabelText("Exposure") as HTMLSelectElement).value).toBe("internet"));
  });

  it("puts the saved value back and says why when the write is refused", async () => {
    setup({ ...assets, [PATCH]: json(422, { code: "validation_error", message: "That exposure is not one this build knows." }) });

    const select = (await screen.findByLabelText("Exposure")) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "internet" } });

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    await waitFor(() => expect((screen.getByLabelText("Exposure") as HTMLSelectElement).value).toBe("unknown"));
    expect(within(screen.getByRole("alert")).getByText(/./)).toBeInTheDocument();
  });
});
