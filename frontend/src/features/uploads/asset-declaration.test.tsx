import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router.eager";

type Handler = (init: RequestInit) => Response;
const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const asset = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  identifier: "acme-api.zip",
  kind: "archive",
  exposure: "unknown",
  criticality: "unknown",
  ...over,
});

function setup(handlers: Record<string, Handler | Response>) {
  const calls: { key: string; body: string | null }[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push({ key, body: typeof init.body === "string" ? init.body : null });
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = new ApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter("/projects/p1/overview")} />
    </AppProviders>,
  );
  return { calls };
}

const shell = (assets: unknown[]): Record<string, Handler | Response> => ({
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
  "GET /v1/model-connections": json(200, { items: [] }),
  "GET /v1/projects/p1/assets": json(200, { items: assets, next_cursor: null }),
});

describe("asset exposure and criticality", () => {
  it("shows what each asset declares and writes the owner's choice", async () => {
    let stored = asset("a1");
    const { calls } = setup({
      ...shell([]),
      "GET /v1/projects/p1/assets": () => json(200, { items: [stored], next_cursor: null }),
      "PATCH /v1/projects/p1/assets/a1": (init) => {
        const body = JSON.parse(String(init.body)) as { exposure?: string };
        stored = { ...stored, exposure: body.exposure ?? stored.exposure };
        return json(200, stored);
      },
    });

    const exposure = await screen.findByLabelText("Exposure");
    expect(exposure).toHaveValue("unknown");
    fireEvent.change(exposure, { target: { value: "internet" } });

    expect(await screen.findByLabelText("Exposure")).toHaveValue("internet");
    const patch = calls.find((c) => c.key === "PATCH /v1/projects/p1/assets/a1");
    expect(patch).toBeDefined();
    expect(JSON.parse(patch!.body ?? "{}")).toEqual({ exposure: "internet" });
  });

  it("writes criticality on its own, without resending exposure", async () => {
    const { calls } = setup({
      ...shell([asset("a1", { exposure: "internal" })]),
      "PATCH /v1/projects/p1/assets/a1": json(200, asset("a1", { exposure: "internal", criticality: "high" })),
    });

    fireEvent.change(await screen.findByLabelText("Criticality"), { target: { value: "high" } });

    await waitFor(() => expect(calls.some((c) => c.key === "PATCH /v1/projects/p1/assets/a1")).toBe(true));
    const patch = calls.find((c) => c.key === "PATCH /v1/projects/p1/assets/a1");
    expect(JSON.parse(patch!.body ?? "{}")).toEqual({ criticality: "high" });
  });

  it("says what the server refused and offers to read the saved values again", async () => {
    setup({
      ...shell([asset("a1")]),
      "PATCH /v1/projects/p1/assets/a1": json(422, { code: "invalid_criticality", message: "That value is not allowed." }),
    });

    fireEvent.change(await screen.findByLabelText("Criticality"), { target: { value: "critical" } });

    expect(await screen.findByText(/That value is not allowed\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read the saved values again" })).toBeInTheDocument();
  });

  it("says there is nothing to declare yet", async () => {
    setup(shell([]));

    expect(await screen.findByText("No assets yet")).toBeInTheDocument();
    expect(
      screen.getByText("Upload an archive or import a repository on the project overview, and its assets are listed here with the declaration you give each one."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the project overview" })).toBeInTheDocument();
  });
});
