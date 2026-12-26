import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { createApiClient } from "../../authentication/api";
import { accountBody, json } from "../../../testing/http";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };
const openapiAsset = { id: "a1", identifier: "billing.openapi.json", kind: "openapi", exposure: "unknown", criticality: "unknown" };
const sourceAsset = { id: "a2", identifier: "src.zip", kind: "source", exposure: "unknown", criticality: "unknown" };

const stored = {
  id: "ver-1",
  artifact_id: "art-1",
  label: "v1",
  digest: "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  size_bytes: 2048,
  created_at: "2026-12-24T20:00:00Z",
};

const postKey = (label = "v1") => `POST /v1/projects/p1/assets/a1/contracts?label=${label}`;

type Handler = Response | ((init: RequestInit) => Response | Promise<Response>);

function setup(extra: Record<string, Handler> = {}, route = "/projects/p1/assets/a1/contract") {
  const calls: string[] = [];
  const bodies: unknown[] = [];
  const handlers: Record<string, Handler> = {
    "GET /v1/projects/p1": json(200, project),
    "GET /v1/projects/p1/assets": json(200, { items: [openapiAsset], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/model-connections": json(200, { items: [] }),
    "GET /v1/account": json(200, accountBody()),
    ...extra,
  };
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    bodies.push(init.body);
    const h = key === "GET /v1/session" && handlers[key] === undefined ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? await h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(route)} />
    </AppProviders>,
  );
  return { calls, bodies };
}

const document = () => new File(['{"openapi":"3.0.3"}'], "billing.openapi.json", { type: "application/json" });

const choose = async (file: File) =>
  userEvent.upload(await screen.findByLabelText("OpenAPI document"), file, { applyAccept: false });

const submit = async (label?: string) => {
  if (label !== undefined) await userEvent.type(screen.getByLabelText("Label"), label);
  await userEvent.click(screen.getByRole("button", { name: "Store contract" }));
};

describe("the OpenAPI contract screen, its three states", () => {
  it("says this asset has no contract yet, and stores nothing until a document is chosen", async () => {
    const { calls } = setup();
    expect(await screen.findByText("No contract stored yet")).toBeInTheDocument();
    expect(screen.getByText("billing.openapi.json")).toBeInTheDocument();
    // The document is the whole body, so there is nothing to send before one is chosen.
    expect(screen.getByRole("button", { name: "Store contract" })).toBeDisabled();
    expect(calls.some((call) => call.startsWith("POST"))).toBe(false);
  });

  it("shows the document on its way while the request is in flight", async () => {
    let answer: (response: Response) => void = () => {};
    const pending = new Promise<Response>((resolve) => { answer = resolve; });
    setup({ [postKey()]: () => pending });

    await choose(document());
    await submit("v1");

    expect(await screen.findByText("Storing the contract…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Storing…" })).toBeDisabled();
    expect(screen.queryByText("No contract stored yet")).toBeNull();

    answer(json(201, stored));
    expect(await screen.findByText(stored.digest)).toBeInTheDocument();
    expect(screen.queryByText("Storing the contract…")).toBeNull();
  });

  it("shows the digest and the size the server answered with, not one it worked out", async () => {
    const { bodies } = setup({ [postKey()]: json(201, stored) });
    await choose(document());
    await submit("v1");

    expect(await screen.findByText(stored.digest)).toBeInTheDocument();
    expect(screen.getByText(/2\.0 KB \(2,048 bytes\)/)).toBeInTheDocument();
    expect(screen.getByText("v1")).toBeInTheDocument();
    // The bytes that arrived are the bytes the digest covers, so the file itself is the body: nothing re-serialised it.
    const sent = bodies.find((body) => body instanceof Blob) as Blob;
    expect(sent).toBeDefined();
    await expect(sent.text()).resolves.toBe('{"openapi":"3.0.3"}');
  });

  it("sends the label as it was typed, in the query, and lets the server refuse it", async () => {
    const { calls } = setup({
      [postKey("")]: json(422, { code: "validation_error", message: "label: String should have at least 1 character", request_id: "req-1", retryable: false }),
    });
    await choose(document());
    await submit();

    expect(await screen.findByText(/label: String should have at least 1 character/)).toBeInTheDocument();
    expect(calls).toContain(postKey(""));
  });

  it("keeps the server's own words for a conflict, a refused size and a malformed request", async () => {
    const cases = [
      { status: 409, label: "Conflicting request", said: "This Idempotency-Key was used for a different request." },
      { status: 413, label: "Document too large", said: "The document is larger than this server accepts." },
      { status: 422, label: "Malformed request", said: "The body is not a JSON document." },
    ];
    for (const { status, label, said } of cases) {
      const { unmount } = render(
        <AppProviders client={createApiClient((async (url: string, init: RequestInit) => {
          if (`${init.method} ${url}` === postKey()) return json(status, { code: "refused", message: said, request_id: `req-${status}`, retryable: false });
          if (`${init.method} ${url}` === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
          if (`${init.method} ${url}` === "GET /v1/projects/p1") return json(200, project);
          if (`${init.method} ${url}` === "GET /v1/projects/p1/assets") return json(200, { items: [openapiAsset], next_cursor: null });
          if (`${init.method} ${url}` === "GET /v1/projects/p1/scans") return json(200, { items: [], next_cursor: null });
          if (`${init.method} ${url}` === "GET /v1/account") return json(200, accountBody());
          if (`${init.method} ${url}` === "GET /v1/model-connections") return json(200, { items: [] });
          throw new Error(`unexpected request ${init.method} ${url}`);
        }) as unknown as typeof fetch)} queryClient={createQueryClient()}>
          <RouterProvider router={createTestRouter("/projects/p1/assets/a1/contract")} />
        </AppProviders>,
      );
      await choose(document());
      await submit("v1");
      const alert = await screen.findByRole("alert");
      // The kind of refusal is a label; the server's sentence is on the screen once, with the reference that finds it
      // in the log. Two statements of the same thing in a row was the stutter this replaced.
      expect(alert).toHaveTextContent(label);
      expect(alert).toHaveTextContent(`${said} (ref req-${status})`);
      expect((alert.textContent ?? "").split(said)).toHaveLength(2);
      unmount();
    }
  });

  it("offers no size of its own, so a document the server may refuse is still sent", async () => {
    // The bound is the server's and the contract does not publish it, so the screen cannot quote a number: a big file
    // goes to the server and its 413 is what the reader sees.
    const { calls } = setup({
      [postKey()]: json(413, { code: "too_large", message: "The document is larger than this server accepts.", request_id: "req-9", retryable: false }),
    });
    const big = document();
    Object.defineProperty(big, "size", { value: 40 * 1024 * 1024 });
    await choose(big);
    await submit("v1");

    expect(await screen.findByText(/larger than this server accepts/)).toBeInTheDocument();
    expect(calls).toContain(postKey());
    expect(screen.queryByText(/\bMiB\b/)).toBeNull();
  });

  it("does not offer a contract form for an asset that is not an openapi asset", async () => {
    const { calls } = setup(
      { "GET /v1/projects/p1/assets": json(200, { items: [sourceAsset], next_cursor: null }) },
      "/projects/p1/assets/a2/contract",
    );
    expect(await screen.findByText("This asset does not hold a contract")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Store contract" })).toBeNull();
    expect(calls.some((call) => call.startsWith("POST"))).toBe(false);
  });

  it("says the id is not this project's asset rather than pretending there is one", async () => {
    setup({ "GET /v1/projects/p1/assets": json(200, { items: [openapiAsset], next_cursor: null }) }, "/projects/p1/assets/missing/contract");
    // The heading says "yet" because this state is not only a refusal: the same panel is where the reader creates
    // the asset the address names, so the copy and this assertion move together.
    expect(await screen.findByText("No asset with this id yet")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Store contract" })).toBeNull());
  });
});
