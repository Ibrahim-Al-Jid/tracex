import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { ApiClient } from "../../api/client";
import { AppProviders, createQueryClient } from "../../app/providers";
import { createTestRouter } from "../../app/router.eager";

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });

function setup(handlers: Record<string, Response | ((init: RequestInit) => Response | Promise<Response>)>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const router = createTestRouter("/projects");
  render(
    <AppProviders client={new ApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { calls, router };
}

const empty = { "GET /v1/projects": json(200, { items: [], next_cursor: null }) };
const nameField = async () => within(await screen.findByRole("main")).findByLabelText("Project name");
const submit = () => userEvent.click(screen.getByRole("button", { name: "New Project" }));

describe("create project form (B7)", () => {
  it("treats a name of only spaces as empty and sends nothing", async () => {
    const { calls } = setup(empty);
    await userEvent.type(await nameField(), "     ");
    await submit();
    expect(await screen.findByText("Enter a project name.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("refuses a name longer than 120 characters and accepts exactly 120", async () => {
    let body = "";
    const { calls } = setup({
      ...empty,
      "POST /v1/projects": (init) => { body = init.body as string; return json(409, { code: "conflict", message: "stop here", request_id: "r" }); },
    });
    await userEvent.click(await nameField());
    await userEvent.paste("a".repeat(121));
    await submit();
    expect(await screen.findByText("Use at most 120 characters.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
    await userEvent.clear(await nameField());
    await userEvent.paste("a".repeat(120));
    await submit();
    await waitFor(() => expect(JSON.parse(body)).toEqual({ name: "a".repeat(120) }));
  });

  it("trims the name before it is sent", async () => {
    let body = "";
    setup({ ...empty, "POST /v1/projects": (init) => { body = init.body as string; return json(409, { code: "conflict", message: "stop here", request_id: "r" }); } });
    await userEvent.type(await nameField(), "  acme-api  ");
    await submit();
    await waitFor(() => expect(JSON.parse(body)).toEqual({ name: "acme-api" }));
  });

  it("links the field to its hint, then to its error, and marks it invalid", async () => {
    setup(empty);
    const field = await nameField();
    expect(field).toHaveAttribute("aria-describedby", "project-name-hint");
    expect(field).not.toHaveAttribute("aria-invalid");
    await submit();
    await screen.findByText("Enter a project name.");
    expect(field).toHaveAttribute("aria-invalid", "true");
    expect(field).toHaveAttribute("aria-describedby", "project-name-error");
  });

  it("shows the server's refusal with its request reference, keeps the name, and stays on the list", async () => {
    const { router } = setup({
      ...empty,
      "POST /v1/projects": json(409, { code: "conflict", message: "A project with this name exists.", request_id: "req-42" }),
    });
    await userEvent.type(await nameField(), "Alpha");
    await submit();
    expect(await screen.findByText("A project with this name exists. (ref req-42)")).toBeInTheDocument();
    expect(await nameField()).toHaveValue("Alpha");
    expect(router.state.location.pathname).toBe("/projects");
  });

  it("disables the button while the project is being created", async () => {
    let release: (r: Response) => void = () => undefined;
    const held = new Promise<Response>((resolve) => { release = resolve; });
    setup({ ...empty, "POST /v1/projects": () => held });
    await userEvent.type(await nameField(), "Alpha");
    await submit();
    expect(await screen.findByRole("button", { name: "Creating..." })).toBeDisabled();
    release(json(409, { code: "conflict", message: "done", request_id: "r" }));
    expect(await screen.findByRole("button", { name: "New Project" })).toBeEnabled();
  });
});
