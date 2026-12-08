import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";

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
      <RouterProvider router={createTestRouter("/settings/models")} />
    </AppProviders>,
  );
  return { calls };
}

const base = {
  "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
  "GET /v1/model-connections": json(200, { items: [] }),
  // What this deployment serves, from the catalogue the gateway dispatches to.
  "GET /v1/model-connections/providers": json(200, { items: ["openrouter", "openai", "anthropic", "gemini"] }),
};
const add = () => userEvent.click(screen.getByRole("button", { name: "Add connection" }));
/** A provider is chosen, never assumed: the field starts empty and only offers what the deployment serves. */
const chooseProvider = async (value = "openrouter") => {
  // The field is disabled until the deployment's list arrives, so the option is what to wait for.
  await screen.findByRole("option", { name: value });
  await userEvent.selectOptions(screen.getByLabelText("Provider"), value);
};

describe("add model connection form (B7)", () => {
  it("offers only the providers this deployment serves, and starts on none", async () => {
    setup(base);
    // Wait for the served list: the field offers nothing until the deployment says what it accepts.
    await screen.findByRole("option", { name: "openrouter" });
    const provider = screen.getByLabelText("Provider");
    // No default: a provider nobody chose is a value the form would submit for them.
    expect(provider).toHaveValue("");
    const options = Array.from((provider as HTMLSelectElement).options, (o) => o.value);
    expect(options).toEqual(["", "openrouter", "openai", "anthropic", "gemini"]);
  });

  it("says so plainly when the deployment serves no provider at all", async () => {
    setup({ ...base, "GET /v1/model-connections/providers": json(200, { items: [] }) });
    expect(await screen.findByText(/accepts no model provider, so a connection cannot be added here/)).toBeInTheDocument();
    expect(screen.getByLabelText("Provider")).toBeDisabled();
  });

  it("says the provider list could not be read instead of offering a guess", async () => {
    setup({ ...base, "GET /v1/model-connections/providers": json(500, { code: "internal_error", message: "boom" }) });
    expect(await screen.findByText(/provider list could not be read/)).toBeInTheDocument();
    expect(screen.getByLabelText("Provider")).toBeDisabled();
  });

  it("masks the key, turns autocomplete off and describes the rule in a hint", async () => {
    setup(base);
    const key = await screen.findByLabelText("API key");
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveAttribute("autocomplete", "off");
    expect(document.getElementById(key.getAttribute("aria-describedby") ?? "")).toHaveTextContent("never stored in this browser");
  });

  it("asks for a provider when none is chosen, and sends nothing", async () => {
    const { calls } = setup(base);
    await screen.findByLabelText("Provider");
    await userEvent.type(screen.getByLabelText("API key"), "sk-test-123456");
    await add();
    expect(await screen.findByText("Enter a provider.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("accepts a key of exactly 8 characters and refuses one of 513", async () => {
    let body = "";
    const { calls } = setup({
      ...base,
      "POST /v1/model-connections": (init) => { body = init.body as string; return json(201, { id: "c2", provider: "fake", status: "ready", created_at: "" }); },
    });
    await chooseProvider();
    await userEvent.click(await screen.findByLabelText("API key"));
    await userEvent.paste("k".repeat(513));
    await add();
    await screen.findAllByRole("alert");
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
    await userEvent.clear(screen.getByLabelText("API key"));
    await userEvent.type(screen.getByLabelText("API key"), "12345678");
    await add();
    await waitFor(() => expect(JSON.parse(body)).toEqual({ provider: "openrouter", api_key: "12345678" }));
  });

  it("keeps the chosen provider after a save and clears only the key", async () => {
    setup({
      ...base,
      "POST /v1/model-connections": json(201, { id: "c2", provider: "openrouter", status: "pending_verification", created_at: "" }),
    });
    await chooseProvider("openrouter");
    await userEvent.type(screen.getByLabelText("API key"), "sk-test-123456");
    await add();
    await waitFor(() => expect(screen.getByLabelText("API key")).toHaveValue(""));
    expect(screen.getByLabelText("Provider")).toHaveValue("openrouter");
  });

  it("verifies a saved key, shows the provider models and lets the user keep a free model", async () => {
    let ready = false;
    let saved: unknown = null;
    const c = { id: "free-test", provider: "openrouter", created_at: "2026-12-07T00:00:00Z" };
    const { calls } = setup({
      ...base,
      "GET /v1/account": json(200, { id: "acc-1", default_model: null }),
      "PUT /v1/account/default-model": (init) => {
        saved = JSON.parse(init.body as string).preference;
        return json(200, { id: "acc-1", default_model: saved });
      },
      "GET /v1/model-connections": () => json(200, { items: ready ? [{ ...c, status: "ready" }] : [] }),
      "POST /v1/model-connections": json(201, { ...c, status: "pending_verification" }),
      "POST /v1/model-connections/free-test/verify": () => { ready = true; return json(200, { status: "ready" }); },
      "GET /v1/model-connections/free-test/models": json(200, {
        items: ["example/paid", "example/text:free"], free_items: ["example/text:free"],
      }),
    });
    await chooseProvider();
    await userEvent.type(screen.getByLabelText("API key"), "sk-test-123456");
    await add();
    expect(await screen.findByRole("option", { name: "example/paid" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("checkbox", { name: "Free models only" }));
    expect(screen.queryByRole("option", { name: "example/paid" })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Model"), "example/text:free");
    expect(screen.getByLabelText("Model")).toHaveValue("example/text:free");
    await userEvent.click(screen.getByRole("button", { name: "Set as account default" }));
    expect(await screen.findByText("Account default", { exact: true })).toBeInTheDocument();
    expect(saved).toEqual({ connection_id: "free-test", model_id: "example/text:free" });
    expect(calls.indexOf("POST /v1/model-connections/free-test/verify"))
      .toBeLessThan(calls.indexOf("GET /v1/model-connections/free-test/models"));
  });

  it("shows the server's refusal with its reference and keeps the key for another try", async () => {
    setup({
      ...base,
      "POST /v1/model-connections": json(422, { code: "invalid_request", message: "This provider is not supported.", request_id: "req-8" }),
    });
    await chooseProvider();
    await userEvent.type(await screen.findByLabelText("API key"), "sk-test-123456");
    await add();
    expect(await screen.findByText("This provider is not supported. (ref req-8)")).toBeInTheDocument();
    expect(screen.getByLabelText("API key")).toHaveValue("sk-test-123456");
  });

  it("does not display or persist credential details echoed in an error envelope", async () => {
    const key = "synthetic-credential-marker";
    setup({ ...base, "POST /v1/model-connections": json(502, {
      code: "provider_failure", message: `internal diagnostic\ncredential=${key}`, request_id: `trace\n${key}`,
    }) });
    await chooseProvider();
    await userEvent.type(await screen.findByLabelText("API key"), key);
    await add();
    expect(await screen.findByRole("alert")).toHaveTextContent("The model connection could not be saved.");
    expect(document.body).not.toHaveTextContent(key);
    expect(JSON.stringify({ local: localStorage, session: sessionStorage })).not.toContain(key);
  });
});
