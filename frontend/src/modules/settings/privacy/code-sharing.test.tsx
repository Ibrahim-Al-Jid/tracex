import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

function setup(handlers: Record<string, Response | ((init: RequestInit) => Response)>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/settings/code-sharing")} />
    </AppProviders>,
  );
  return { calls };
}

const connections = {
  "GET /v1/model-connections": json(200, { items: [] }),
  // The settings screen's connection form reads the served provider list on the same screen.
  "GET /v1/model-connections/providers": json(200, { items: ["openrouter"] }),
};

describe("code sharing (B7)", () => {
  it("turns source sharing on and shows the answer the server stored", async () => {
    let stored = false;
    let body: unknown = null;
    setup({
      ...connections,
      "GET /v1/account/code-sharing": () => json(200, { share_code_with_models: stored }),
      "PUT /v1/account/code-sharing": (init) => {
        body = JSON.parse(init.body as string);
        stored = (body as { share_code_with_models: boolean }).share_code_with_models;
        return json(200, { share_code_with_models: stored });
      },
    });

    const toggle = await screen.findByLabelText("Send source code to the model");
    await waitFor(() => expect(toggle).not.toBeChecked());
    expect(screen.getByText("off")).toBeInTheDocument();

    await userEvent.click(toggle);
    await waitFor(() => expect(body).toEqual({ share_code_with_models: true }));
    await waitFor(() => expect(toggle).toBeChecked());
    expect(screen.getByText("on")).toBeInTheDocument();
  });

  it("says what sharing off means for a model scan, not that the model is skipped", async () => {
    setup({
      ...connections,
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
    });

    expect(await screen.findByText(/While it is off, a scan that uses a model sends no source: model analysis runs on findings and metadata\./)).toBeInTheDocument();
    // The hint used to say the specialists answer from the checks that need none. The flag does not stop the model
    // call; it stops source files going into it.
    expect(screen.queryByText(/checks that need none|specialists answer/i)).not.toBeInTheDocument();
  });

  it("turns sharing off again without an idempotency-driven replay", async () => {
    let stored = true;
    const bodies: unknown[] = [];
    const { calls } = setup({
      ...connections,
      "GET /v1/account/code-sharing": () => json(200, { share_code_with_models: stored }),
      "PUT /v1/account/code-sharing": (init) => {
        bodies.push(JSON.parse(init.body as string));
        stored = false;
        return json(200, { share_code_with_models: stored });
      },
    });

    const toggle = await screen.findByLabelText("Send source code to the model");
    await waitFor(() => expect(toggle).toBeChecked());
    await userEvent.click(toggle);
    await waitFor(() => expect(toggle).not.toBeChecked());
    expect(bodies).toEqual([{ share_code_with_models: false }]);
    expect(calls.filter((c) => c === "PUT /v1/account/code-sharing")).toHaveLength(1);
  });

  it("keeps the stored value and explains a failed change", async () => {
    setup({
      ...connections,
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
      "PUT /v1/account/code-sharing": json(500, { code: "internal_error", message: "The setting could not be saved.", request_id: "req-9" }),
    });

    const toggle = await screen.findByLabelText("Send source code to the model");
    await waitFor(() => expect(toggle).not.toBeChecked());
    await userEvent.click(toggle);
    expect((await screen.findByRole("alert")).textContent).toContain("The setting could not be saved.");
    expect((await screen.findByRole("alert")).textContent).toContain("req-9");
    expect(toggle).not.toBeChecked();
    expect(screen.getByText("off")).toBeInTheDocument();
  });

  it("does not offer a change while the current value is unknown", async () => {
    const { calls } = setup({
      ...connections,
      "GET /v1/account/code-sharing": json(403, { code: "forbidden", message: "The setting could not be read.", request_id: "req-7" }),
    });

    const toggle = await screen.findByLabelText("Send source code to the model");
    expect((await screen.findByRole("alert")).textContent).toContain("The setting could not be read.");
    expect(toggle).toBeDisabled();
    expect(screen.queryByText("off")).not.toBeInTheDocument();
    await userEvent.click(toggle);
    expect(calls.some((c) => c.startsWith("PUT"))).toBe(false);
  });
});
