import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";
import { json } from "../../testing/http";

/**
 * A connection that stops working is the question the verification history answers, and it is read from the screen where
 * the connection lives. The route was served and nothing called it; this holds it to being called from here, and only
 * once the reader asks for it.
 */
function setup(calls: string[]) {
  const connection = { id: "c1", provider: "openrouter", status: "invalid", created_at: "2026-12-01T10:00:00Z" };
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    if (key === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
    if (key === "GET /v1/model-connections") return json(200, { items: [connection] });
    if (key === "GET /v1/model-connections/c1/history") {
      return json(200, { items: [
        { status: "ready", error_code: null, verified_at: "2026-12-01T10:00:05Z", duration_ms: 210, created_at: "2026-12-01T10:00:05Z" },
        { status: "invalid", error_code: "invalid_api_key", verified_at: "2026-12-02T09:00:00Z", duration_ms: 180, created_at: "2026-12-02T09:00:00Z" },
      ] });
    }
    if (key === "GET /v1/account") {
      return json(200, { id: "acc-1", name: "Ibrahim", email: "i@example.com", avatar_url: null, username: "ibrahim",
        created_at: "2026-12-01T00:00:00Z", default_model: null });
    }
    if (key.startsWith("GET /v1/")) return json(200, { items: [], next_cursor: null });
    throw new Error(`unexpected request ${key}`);
  });
  const router = createTestRouter("/settings/models");
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
}

describe("the verification history of a connection", () => {
  it("is read only when the reader opens it, and shows what each attempt did", async () => {
    const calls: string[] = [];
    setup(calls);
    const summary = await screen.findByText("Verification history");
    expect(calls).not.toContain("GET /v1/model-connections/c1/history");

    await userEvent.click(summary);

    expect(await screen.findByText("invalid_api_key")).toBeInTheDocument();
    expect(screen.getByText("210 ms")).toBeInTheDocument();
    expect(calls.filter((c) => c === "GET /v1/model-connections/c1/history")).toHaveLength(1);
  });
});
