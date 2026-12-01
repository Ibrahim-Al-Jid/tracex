import { render, screen, waitFor } from "@testing-library/react";
import { App } from "./App";
import { ApiClient } from "./api/client";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("App", () => {
  it("shows a sign-in link when unauthenticated", async () => {
    const client = new ApiClient(vi.fn().mockResolvedValue(json(401, { code: "unauthenticated", message: "Sign in required." })));
    render(<App client={client} />);
    expect((await screen.findByText("Sign in")).getAttribute("href")).toBe("/api/auth/login");
  });

  it("lists the account's projects", async () => {
    const client = new ApiClient(vi.fn().mockResolvedValue(json(200, { items: [{ id: "1", name: "Alpha", state: "active", created_at: "" }], limit: 50, offset: 0 })));
    render(<App client={client} />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeTruthy());
    expect(screen.getByRole("navigation", { name: "Projects" })).toBeTruthy();
  });

  it("shows a safe error with the request reference", async () => {
    const client = new ApiClient(vi.fn().mockResolvedValue(json(500, { code: "internal_error", message: "Something went wrong.", request_id: "abc" })));
    render(<App client={client} />);
    expect((await screen.findByRole("alert")).textContent).toContain("abc");
  });
});
