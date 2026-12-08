import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../authentication/api";
import { AppProviders, createQueryClient } from "../../app/providers/providers";
import { createTestRouter } from "../../app/router/router.eager";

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
  const router = createTestRouter("/home?new=1");
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { calls, router };
}

const empty = { "GET /v1/projects": json(200, { items: [], next_cursor: null }) };
const nameField = () => screen.findByLabelText("Project name");
const submit = () => userEvent.click(screen.getByText("Create project", { selector: "button" }));

describe("create project form (B7)", () => {
  it("treats a name of only spaces as empty and sends nothing", async () => {
    const { calls } = setup(empty);
    await userEvent.type(await nameField(), "     ");
    await submit();
    expect(await screen.findByText("Enter a project name.")).toBeInTheDocument();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("limits the name to 120 characters", async () => {
    let body = "";
    setup({
      ...empty,
      "POST /v1/projects": (init) => { body = init.body as string; return json(409, { code: "conflict", message: "stop here", request_id: "r" }); },
    });
    await userEvent.click(await nameField());
    await userEvent.paste("a".repeat(121));
    expect(await nameField()).toHaveValue("a".repeat(120));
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

  it("offers input types in the create dialog", async () => {
    setup(empty);
    await nameField();
    expect(screen.getByText("Source code")).toBeInTheDocument();
    await userEvent.click(screen.getByText("GitHub repositories"));
    expect(screen.getByText("Choose a repository and branch after creating the project.")).toBeInTheDocument();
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
    expect(router.state.location.pathname).toBe("/home");
  });

  it("disables the button while the project is being created", async () => {
    let release: (r: Response) => void = () => undefined;
    const held = new Promise<Response>((resolve) => { release = resolve; });
    setup({ ...empty, "POST /v1/projects": () => held });
    await userEvent.type(await nameField(), "Alpha");
    await submit();
    expect(await screen.findByText("Working…", { selector: "button" })).toBeDisabled();
    release(json(409, { code: "conflict", message: "done", request_id: "r" }));
    expect(await screen.findByText("Create project", { selector: "button" })).toBeEnabled();
  });
});
