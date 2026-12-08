import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { RequireSession } from "../../authentication/session";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { ModelConnectionPicker } from "./ModelConnectionPicker";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });
const ready = { id: "c-ready-0001", provider: "openrouter", status: "ready" };

/** The picker as a page uses it: the choice lives above it and the reader can see what is chosen. */
function Harness({ initial }: { initial: string | null }) {
  const [value, setValue] = useState<string | null>(initial);
  return (
    <>
      <ModelConnectionPicker value={value} onChange={setValue} />
      <output data-testid="chosen">{value ?? "none"}</output>
    </>
  );
}

function setup(handlers: Record<string, Handler | Response>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION : handlers[key.split("?")[0] ?? key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  // The picker reads the session, so it is rendered the way a page renders it: inside the session guard.
  const router = createMemoryRouter(
    [{ element: <RequireSession />, children: [{ path: "/", element: <Harness initial="c-ready-0001" /> }] }],
    { initialEntries: ["/"] },
  );
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { queryClient };
}

describe("the model connection picker", () => {
  it("keeps the chosen connection while the list is still loading", async () => {
    // No answer yet: the list is empty for want of one, which is not the same as the connection being gone.
    setup({});
    await new Promise((r) => setTimeout(r, 10));

    expect(screen.getByTestId("chosen")).toHaveTextContent("c-ready-0001");
    // The select still carries the choice rather than showing a blank control.
    expect((screen.getByLabelText(/Model connection/) as HTMLSelectElement).value).toBe("c-ready-0001");
  });

  it("keeps the chosen connection when the answer names it", async () => {
    setup({ "GET /v1/model-connections": json(200, { items: [ready] }) });

    await waitFor(() => expect((screen.getByLabelText(/Model connection/) as HTMLSelectElement).value).toBe("c-ready-0001"));
    expect(screen.getByTestId("chosen")).toHaveTextContent("c-ready-0001");
  });

  it("clears a connection the answer says is no longer ready", async () => {
    setup({ "GET /v1/model-connections": json(200, { items: [{ ...ready, status: "invalid" }] }) });

    await waitFor(() => expect(screen.getByTestId("chosen")).toHaveTextContent("none"));
    // And the screen says why, rather than clearing the choice silently.
    expect(await screen.findByText(/No ready connection/)).toBeInTheDocument();
  });
});
