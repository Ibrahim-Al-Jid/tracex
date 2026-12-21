import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { accountBody, json, MIB } from "../../../testing/http";

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };

function setup(extra: Record<string, Response | ((init: RequestInit) => Response)> = {}) {
  const calls: string[] = [];
  const handlers: Record<string, Response | ((init: RequestInit) => Response)> = {
    "GET /v1/projects/p1": json(200, project),
    "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/model-connections": json(200, { items: [] }),
    "GET /v1/account": json(200, accountBody()),
    ...extra,
  };
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects/p1/intake/source")} />
    </AppProviders>,
  );
  return { calls };
}

const choose = async (file: File) => userEvent.upload(await screen.findByLabelText("Source archive"), file, { applyAccept: false });
const zip = (name = "src.zip") => new File([new Uint8Array([80, 75, 3, 4])], name, { type: "application/zip" });

describe("upload panel, the cases B2 left out (B7)", () => {
  it("rejects an empty archive before any request is sent", async () => {
    const { calls } = setup();
    await choose(new File([], "empty.zip"));
    expect(await screen.findByText("This file is empty.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload archive" })).toBeDisabled();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("rejects an archive over the size limit and says so in its own words", async () => {
    const { calls } = setup();
    const big = zip("big.zip");
    Object.defineProperty(big, "size", { value: 50 * MIB + 1 });
    await choose(big);
    expect(await screen.findByText(/larger than 50 MiB/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload archive" })).toBeDisabled();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("holds the limit the account serves, in the hint and in the refusal, rather than a copy of it", async () => {
    // A server configured below the deployed 50 MiB used to accept an archive this screen had already refused, or
    // refuse one it had passed, because the number lived here as a constant. Both now come from the account response.
    const { calls } = setup({ "GET /v1/account": json(200, accountBody(5 * MIB)) });
    expect(await screen.findByText("One ZIP archive, up to 5 MiB.")).toBeInTheDocument();
    const big = zip("big.zip");
    Object.defineProperty(big, "size", { value: 6 * MIB });
    await choose(big);
    expect(await screen.findByText("This archive is larger than 5 MiB. Split it or upload a smaller snapshot.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload archive" })).toBeDisabled();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });

  it("says the limit is still loading before the account answers, instead of showing one of its own", async () => {
    setup({ "GET /v1/account": (() => new Promise<Response>(() => {})) as never });
    expect(await screen.findByText("One ZIP archive. The size limit loads with your account.")).toBeInTheDocument();
    expect(screen.queryByText(/50 MiB/)).toBeNull();
  });

  it("marks the input invalid and points to the error while the file is refused, then clears both", async () => {
    setup();
    const input = await screen.findByLabelText("Source archive");
    await userEvent.upload(input, new File(["x"], "notes.txt"), { applyAccept: false });
    await screen.findByText(/Upload a .zip archive/);
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAttribute("aria-describedby", "archive-error");
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(input).not.toHaveAttribute("aria-invalid");
    expect(input).toHaveAttribute("aria-describedby", "archive-hint");
    expect(screen.getByText("No file chosen")).toBeInTheDocument();
  });

  it("names the step that failed and shows the server's reference, with no raw server text", async () => {
    setup({
      "POST /v1/projects/p1/assets": json(500, { code: "internal", message: "Something failed.", request_id: "req-3", detail: "psycopg.OperationalError: connection refused" }),
    });
    await choose(zip());
    await userEvent.click(screen.getByRole("button", { name: "Upload archive" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Reserving an upload: Something failed. (ref req-3)");
    expect(alert).not.toHaveTextContent("psycopg");
  });

  it("reads the source list again after an upload, so an empty state cannot outlive the write", async () => {
    // jsdom has no server for the transfer itself, so only the PUT is stubbed; the rest is the real flow.
    class AcceptedUpload {
      upload: { onprogress: ((e: ProgressEvent) => void) | null } = { onprogress: null };
      status = 204;
      responseText = "";
      withCredentials = false;
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      open() {}
      setRequestHeader() {}
      send() {
        this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 1 } as ProgressEvent);
        queueMicrotask(() => this.onload?.());
      }
    }
    vi.stubGlobal("XMLHttpRequest", AcceptedUpload);

    let assetReads = 0;
    const { calls } = setup({
      "GET /v1/projects/p1/assets": () => {
        assetReads += 1;
        return json(200, {
          items: assetReads === 1
            ? []
            : [{ id: "a1", identifier: "src.zip", kind: "source", exposure: "unknown", criticality: "unknown" }],
          next_cursor: null,
        });
      },
      "POST /v1/projects/p1/assets": json(201, { id: "a1", identifier: "src.zip", kind: "source" }),
      "POST /v1/projects/p1/upload-intents": json(201, { id: "i1", upload_url: "/upload/i1" }),
      "POST /v1/projects/p1/artifacts/finalize": json(201, { artifact_id: "art1", artifact_version_id: "ver1", reused: false }),
    });

    expect(await screen.findByText(/No assets yet/)).toBeInTheDocument();
    await choose(zip());
    await userEvent.click(screen.getByRole("button", { name: "Upload archive" }));

    await waitFor(() => expect(calls.filter((c) => c === "GET /v1/projects/p1/assets").length).toBeGreaterThan(1));
    // The block above the panel stops saying there are no sources the moment there is one.
    await waitFor(() => expect(screen.queryByText(/No assets yet/)).toBeNull());
    vi.unstubAllGlobals();
  });

  it("lets the person try again after a failure and offers Clear", async () => {
    setup({ "POST /v1/projects/p1/assets": json(500, { code: "internal", message: "Something failed.", request_id: "req-3" }) });
    await choose(zip());
    await userEvent.click(screen.getByRole("button", { name: "Upload archive" }));
    await screen.findByRole("alert");
    await waitFor(() => expect(screen.getByRole("button", { name: "Upload archive" })).toBeEnabled());
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
