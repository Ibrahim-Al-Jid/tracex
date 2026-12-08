import { QueryClient } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

/** A project answer that never arrives, which is the state this test is about. */
function setup() {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    if (key === "GET /v1/session") return SESSION.clone();
    if (key === "GET /v1/projects") return json(200, { items: [], next_cursor: null });
    return await new Promise<Response>(() => {});
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter("/projects/p1/overview")} />
    </AppProviders>,
  );
}

describe("a screen while its project loads", () => {
  it("shows the page's shape and says what is loading, instead of the word Loading", async () => {
    setup();

    const status = await screen.findByText("Loading the project…");
    expect(status).toHaveAttribute("role", "status");
    expect(document.querySelector("[aria-busy='true']")).not.toBeNull();
    expect(screen.queryByText("Loading…")).toBeNull();
  });
});
