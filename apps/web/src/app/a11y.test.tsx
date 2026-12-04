import axe from "axe-core";
import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { ApiClient } from "../api/client";
import { AppProviders, createQueryClient } from "./providers";
import { createTestRouter } from "./router";

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };

function setup(path: string, handlers: Record<string, Response>) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return h.clone();
  });
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
}

/**
 * Automated part of B5 (WCAG 2.2 AA). jsdom has no layout, so colour contrast and target size cannot be judged here:
 * those rules are off and the contrast pairs are checked against the token table in the manual pass.
 */
const OPTIONS: axe.RunOptions = {
  rules: { "color-contrast": { enabled: false }, "target-size": { enabled: false } },
};

async function violations(): Promise<axe.Result[]> {
  const result = await axe.run(document.body, OPTIONS);
  return result.violations;
}

const session = json(200, { account_id: "acc-1", csrf_token: "tok" });

describe("accessibility (B5)", () => {
  it("sign-in page has no structural violations", async () => {
    setup("/", { "GET /v1/session": session });
    await screen.findByLabelText("Email");
    expect(await violations()).toEqual([]);
  });

  it("projects screen has no structural violations", async () => {
    setup("/projects", { "GET /v1/projects": json(200, { items: [project], next_cursor: null }) });
    await screen.findByRole("heading", { name: "Projects" });
    expect(await violations()).toEqual([]);
  });

  it("project workspace has no structural violations", async () => {
    setup("/projects/p1/overview", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts": json(200, { items: [], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [{ scan_id: "s1", state: "completed", message: "done", ended_at: null }], next_cursor: null }),
      "GET /v1/model-connections": json(200, { items: [{ id: "c1", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" }] }),
    });
    await screen.findByRole("heading", { name: "Alpha" });
    expect(await violations()).toEqual([]);
  });

  it("github intake has no structural violations", async () => {
    setup("/projects/p1/intake", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/github/installations": json(200, {
        items: [{ id: "g1", installation_id: "188919860", permissions: { contents: "read", metadata: "read" }, state: "active", created_at: "2026-12-01T00:00:00Z" }],
        next_cursor: null,
      }),
      "GET /v1/github/installations/g1/repositories": json(200, {
        items: [{ repository_id: 7, full_name: "acme/api", private: true, default_branch: "main" }],
      }),
    });
    await screen.findByText("Installation 188919860");
    expect(await violations()).toEqual([]);
  });

  it("settings has no structural violations", async () => {
    setup("/settings", {
      "GET /v1/model-connections": json(200, { items: [] }),
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
    });
    await screen.findByText("No model connections.");
    expect(await violations()).toEqual([]);
  });
});
