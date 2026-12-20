import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { accountBody, json } from "../../../testing/http";


function setup(path: string, handlers: Record<string, Response | ((init: RequestInit) => Response)>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" && !handlers[key] ? json(200, { account_id: "acc-1", csrf_token: "tok" }) : handlers[key];
    // A review's decisions and tool runs are read beside its report. Empty is the honest default: nobody has decided
    // about these findings and no tool ran, so a fixture that says nothing about them stays as it was.
    if (h === undefined && /^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (h === undefined && /^GET .*\/tools$/.test(key)) return json(200, { items: [] });
    // The upload panel states the archive limit the account serves, so every screen holding one reads the account.
    if (h === undefined && key === "GET /v1/account") return json(200, accountBody());
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
  return { calls };
}

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-01-01T00:00:00Z" };

const running = {
  scan_id: "s1", state: "running", message: "Static analysis is running.", partial: false,
  started_at: "2026-12-03T10:00:00Z", ended_at: null, failure: null, report_available: false, agents: [],
  stages: [
    { stage: "ingest", label: "Prepare source", state: "completed", message: "Source prepared.", reason_code: null, started_at: null, ended_at: null },
    { stage: "static_analysis", label: "Static analysis", state: "running", message: null, reason_code: null, started_at: null, ended_at: null },
    { stage: "report", label: "Publish report", state: "queued", message: null, reason_code: null, started_at: null, ended_at: null },
  ],
};

describe("scan detail (B2)", () => {
  it("shows every stage with its state and cancels the scan", async () => {
    let state = "running";
    const { calls } = setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1/scans/s1/status": () => json(200, { ...running, state, stages: running.stages.map((s) => (s.stage === "static_analysis" ? { ...s, state: state === "running" ? "running" : "cancelled" } : s)) }),
      "POST /v1/projects/p1/scans/s1/cancel": () => { state = "cancelled"; return json(200, { state: "cancelled" }); },
    });

    // The page is the review, and while it runs its heading says so.
    expect(await screen.findByRole("heading", { name: /^Review in progress$/ })).toBeInTheDocument();
    // One current activity leads: the stage running now.
    expect(screen.getByRole("status").textContent).toContain("Static analysis");
    // The stages behind it are history, kept complete.
    await userEvent.click(screen.getByText("Stage history (3)"));
    expect(screen.getByText("1 of 3 stages resolved")).toBeInTheDocument();
    expect(screen.getByText("Prepare source")).toBeInTheDocument();
    expect(screen.getByText("Static analysis")).toBeInTheDocument();
    expect(screen.getByText("Publish report")).toBeInTheDocument();
    expect(screen.getByText("Source prepared.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Cancel scan" }));
    const confirmation = await screen.findByRole("alertdialog", { name: "Cancel this scan?" });
    await userEvent.click(within(confirmation).getByRole("button", { name: "Confirm cancellation" }));
    await waitFor(() => expect(calls).toContain("POST /v1/projects/p1/scans/s1/cancel"));
  });

  it("gives every stage its length, and the running one the time since it started", async () => {
    const startedFourSecondsAgo = new Date(Date.now() - 4_000).toISOString();
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...running,
        stages: [
          { stage: "ingest", label: "Prepare source", state: "completed", message: null, reason_code: null, started_at: "2026-12-03T09:59:00Z", ended_at: "2026-12-03T09:59:03Z" },
          { stage: "static_analysis", label: "Static analysis", state: "running", message: null, reason_code: null, started_at: startedFourSecondsAgo, ended_at: null },
          { stage: "report", label: "Publish report", state: "queued", message: null, reason_code: null, started_at: null, ended_at: null },
        ],
      }),
    });

    expect(await screen.findByRole("heading", { name: /^Review in progress$/ })).toBeInTheDocument();
    // The line that speaks for the review carries how long the running stage has been going.
    expect(screen.getByRole("status").textContent).toMatch(/Static analysis.*· 4\.\ds/);

    await userEvent.click(screen.getByText("Stage history (3)"));
    // A finished stage keeps the length the review recorded.
    const finished = screen.getByText("Prepare source").closest("li") as HTMLElement;
    expect(within(finished).getByText("3.0s")).toBeInTheDocument();
    // A stage that has not started has no length, so the row does not invent one.
    const waiting = screen.getByText("Publish report").closest("li") as HTMLElement;
    expect(within(waiting).queryByText(/\d+ms|\d+(\.\d+)?s$/)).toBeNull();
  });

  it("ends on one action: a finished review opens its results", async () => {
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...running,
        state: "completed",
        message: "The review finished.",
        ended_at: "2026-12-03T10:20:00Z",
        report_available: true,
        stages: running.stages.map((st) => ({ ...st, state: "completed", message: st.message ?? "Done." })),
      }),
    });

    // A finished review is a review, not a scan, and it says how it ended where the reader looks first.
    expect(await screen.findByRole("heading", { name: "Review" })).toBeInTheDocument();
    expect(screen.getByRole("status").textContent).toContain("Publish report");
    // One action, and it is the results, not a separate report screen.
    const open = screen.getByRole("link", { name: /Open results/ });
    expect(open).toHaveAttribute("href", "/projects/p1/reviews/s1");
    expect(screen.queryByRole("button", { name: /Cancel scan/ })).not.toBeInTheDocument();
  });

  it("lists the specialists that ran, with their state", async () => {
    setup("/projects/p1/scans/s3", {
      "GET /v1/projects/p1/scans/s3/status": json(200, {
        ...running,
        scan_id: "s3",
        state: "completed",
        message: "The review finished.",
        report_available: true,
        stages: running.stages.map((s) => ({ ...s, state: "completed" })),
        agents: [
          { agent_id: "AGT-001", name: "Source and configuration specialist", state: "completed", reason_code: null, message: null, started_at: null, ended_at: null, model_calls: 2, tokens: 1200 },
          { agent_id: "AGT-002", name: "Dependency specialist", state: "skipped", reason_code: "no_lockfile", message: "No lockfile was found.", started_at: null, ended_at: null, model_calls: 0, tokens: 0 },
        ],
      }),
    });

    expect(await screen.findByRole("heading", { name: "Specialists" })).toBeInTheDocument();
    expect(screen.getByText("Source and configuration specialist")).toBeInTheDocument();
    expect(screen.getByText("Dependency specialist")).toBeInTheDocument();
    expect(screen.getByText("2 model calls · 1,200 tokens")).toBeInTheDocument();
    expect(screen.getByText("reason: no_lockfile")).toBeInTheDocument();
  });

  it("says the scan could not be read", async () => {
    setup("/projects/p1/scans/s1", { "GET /v1/projects/p1/scans/s1/status": json(500, { detail: "internal_error" }) });

    // A failed read is not a scan that does not exist, and it offers no cancel button for a run it cannot see.
    // The client retries a server error twice, so this waits out the retries before the screen gives up.
    expect(await screen.findByRole("alert", {}, { timeout: 6000 })).toHaveTextContent(/Something went wrong|ref/);
    expect(screen.queryByRole("button", { name: /Cancel/ })).not.toBeInTheDocument();
  });

  it("shows the safe reason code of a failed stage and no cancel button", async () => {
    setup("/projects/p1/scans/s2", {
      "GET /v1/projects/p1/scans/s2/status": json(200, {
        ...running, scan_id: "s2", state: "failed", message: "The review stopped at static analysis.",
        failure: { reason_code: "tool_timeout", message: "The analysis tool ran out of time." },
        stages: [
          { stage: "ingest", label: "Prepare source", state: "completed", message: null, reason_code: null, started_at: null, ended_at: null },
          { stage: "static_analysis", label: "Static analysis", state: "failed", message: null, reason_code: "tool_timeout", started_at: null, ended_at: null },
          { stage: "report", label: "Publish report", state: "skipped", message: null, reason_code: "upstream_failed", started_at: null, ended_at: null },
        ],
      }),
    });
    expect(await screen.findByText("reason: tool_timeout")).toBeInTheDocument();
    expect(screen.getByText("reason: upstream_failed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel scan" })).not.toBeInTheDocument();
  });
});

describe("upload panel (B2)", () => {
  it("rejects a non-zip archive before any request is sent", async () => {
    const { calls } = setup("/projects/p1/intake/source", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    });
    const input = await screen.findByLabelText("Source archive");
    await userEvent.upload(input, new File(["not a zip"], "notes.txt", { type: "text/plain" }), { applyAccept: false });
    expect(await screen.findByText(/Upload a .zip archive/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Upload archive" })).toBeDisabled();
    expect(calls.some((c) => c.startsWith("POST"))).toBe(false);
  });
});

const artifact = {
  artifact_id: "art1", artifact_version_id: "ver1", asset_id: "a1", kind: "source",
  digest: "0123456789abcdef0123456789abcdef", size_bytes: 2048, created_at: "2026-12-03T09:00:00Z",
};

const scanCreated = {
  scan_id: "s9", state: "queued", message: "The scan is queued.", partial: false,
  started_at: null, ended_at: null, failure: null, report_available: false, agents: [],
  stages: [{ stage: "ingest", label: "Prepare source", state: "queued", message: null, reason_code: null, started_at: null, ended_at: null }],
};

function workspaceHandlers(connections: unknown) {
  return {
    "GET /v1/projects/p1": json(200, project),
    "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [artifact], next_cursor: null }),
    "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    "GET /v1/model-connections": json(200, connections),
    "GET /v1/account/code-sharing": json(200, { share_code_with_models: false }),
    "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
    "GET /v1/projects/p1/scans/s9/status": json(200, scanCreated),
  };
}

describe("project overview, routine labels (item 5)", () => {
  it("offers one choice per source and defaults to the source with the latest upload", async () => {
    setup("/projects/p1/overview", {
      ...workspaceHandlers({ items: [] }),
      "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, {
        items: [
          artifact,
          { ...artifact, asset_id: "a2", artifact_version_id: "ver2" },
          { ...artifact, artifact_version_id: "ver3", created_at: "2026-12-04T09:00:00Z" },
        ],
        next_cursor: null,
      }),
      "GET /v1/projects/p1/assets": json(200, { items: [
        { id: "a1", identifier: "app.zip", kind: "source" },
        { id: "a2", identifier: "library.zip", kind: "source" },
      ] }),
    });
    // Wait for the panel itself, not just the shell: the project is still loading until it is there.
    await screen.findByRole("button", { name: "Start review" });
    const main = screen.getByRole("main");

    // Active is the normal case, so it is not a badge. A project on its way out still says so.
    expect(within(main).queryByText("active")).toBeNull();
    const picker = within(main).getByRole("combobox", { name: "Source" });
    await within(picker).findByRole("option", { name: "app.zip" });
    expect(within(picker).getAllByRole("option")).toHaveLength(2);
    expect(picker).toHaveValue("a1");
  });
});

describe("model connection picker (B7)", () => {
  it("says what the review will do before it starts, with unknown context named as unknown", async () => {
    setup("/projects/p1/overview", workspaceHandlers({ items: [] }));

    // One action, and above it the three things a person would otherwise only find out after starting.
    expect(await screen.findByRole("button", { name: "Start review" })).toBeInTheDocument();
    // No connection picked, so there is no seam: the sharing setting cannot change what this review does, and the line
    // does not pretend otherwise.
    expect(screen.getByText("Deterministic checks only: no model connection is picked.")).toBeInTheDocument();
    expect(screen.queryByText(/code sharing/i)).not.toBeInTheDocument();
    expect(screen.getByText("Ranking context: exposure Unknown, criticality Unknown.")).toBeInTheDocument();
  });

  it("pins the ready connection and model the owner picks", async () => {
    let body: unknown = null;
    setup("/projects/p1/overview", {
      ...workspaceHandlers({
        items: [
          { id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" },
          { id: "conn-pending", provider: "openai", status: "pending_verification", created_at: "2026-12-01T00:00:00Z" },
        ],
      }),
      "GET /v1/model-connections/conn-ready/models": json(200, {
        items: ["example/text:free"], free_items: ["example/text:free"],
      }),
      "POST /v1/projects/p1/scans": (init) => { body = JSON.parse(init.body as string); return json(202, { scan_id: "s9" }); },
    });

    const picker = await screen.findByLabelText("Model connection");
    await within(picker).findByRole("option", { name: /openrouter/ });
    // Only a ready connection can be pinned, so the pending one is not offered.
    expect(within(picker).queryByRole("option", { name: /openai/ })).not.toBeInTheDocument();
    await userEvent.selectOptions(picker, "conn-ready");
    expect(screen.getByRole("button", { name: "Start review" })).toBeDisabled();
    await userEvent.selectOptions(await screen.findByLabelText("Model", { exact: true }), "example/text:free");
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    await waitFor(() => expect(body).toEqual({
      asset_id: "a1", model_connection_id: "conn-ready", model_id: "example/text:free",
    }));
  });

  it("keeps the deterministic-only scan when nothing is picked", async () => {
    let body: unknown = null;
    setup("/projects/p1/overview", {
      ...workspaceHandlers({ items: [{ id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" }] }),
      "POST /v1/projects/p1/scans": (init) => { body = JSON.parse(init.body as string); return json(202, { scan_id: "s9" }); },
    });

    expect(await screen.findByLabelText("Model connection")).toHaveValue("");
    await userEvent.click(screen.getByRole("button", { name: "Start review" }));
    await waitFor(() => expect(body).toEqual({ asset_id: "a1", model_connection_id: null }));
  });

  it("says model analysis still runs on findings and metadata when code sharing is off", async () => {
    setup("/projects/p1/overview", workspaceHandlers({ items: [{ id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" }] }));
    const picker = await screen.findByLabelText("Model connection");
    await within(picker).findByRole("option", { name: /openrouter/ });
    await userEvent.selectOptions(picker, "conn-ready");

    expect(await screen.findByText("Code sharing is off: model analysis runs on findings and metadata, and your source files are never sent.")).toBeInTheDocument();
  });

  it("says the model reads the source when code sharing is on", async () => {
    setup("/projects/p1/overview", {
      ...workspaceHandlers({ items: [{ id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" }] }),
      "GET /v1/account/code-sharing": json(200, { share_code_with_models: true }),
    });
    const picker = await screen.findByLabelText("Model connection");
    await within(picker).findByRole("option", { name: /openrouter/ });
    await userEvent.selectOptions(picker, "conn-ready");

    expect(await screen.findByText("Deterministic checks, then model analysis on the connection you picked, with the source it reads.")).toBeInTheDocument();
  });

  it("says it is still reading the setting rather than guessing it", async () => {
    setup("/projects/p1/overview", {
      ...workspaceHandlers({ items: [{ id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" }] }),
      "GET /v1/account/code-sharing": (() => new Promise<Response>(() => {})) as never,
    });
    const picker = await screen.findByLabelText("Model connection");
    await within(picker).findByRole("option", { name: /openrouter/ });
    await userEvent.selectOptions(picker, "conn-ready");

    expect(await screen.findByText("Reading this account's code sharing setting…")).toBeInTheDocument();
  });

  it("says it cannot tell whether source is sent when the setting cannot be read", async () => {
    setup("/projects/p1/overview", {
      ...workspaceHandlers({ items: [{ id: "conn-ready", provider: "openrouter", status: "ready", created_at: "2026-12-01T00:00:00Z" }] }),
      "GET /v1/account/code-sharing": json(500, { code: "internal_error", message: "boom" }),
    });
    const picker = await screen.findByLabelText("Model connection");
    await within(picker).findByRole("option", { name: /openrouter/ });
    await userEvent.selectOptions(picker, "conn-ready");

    expect(await screen.findByText("This account's code sharing setting could not be read, so this page cannot say whether your source files are sent.", {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("says where a connection comes from when none is ready", async () => {
    setup("/projects/p1/overview", {
      ...workspaceHandlers({ items: [{ id: "conn-pending", provider: "openai", status: "pending_verification", created_at: "2026-12-01T00:00:00Z" }] }),
    });

    const picker = await screen.findByLabelText("Model connection");
    expect(await screen.findByText(/No ready connection\. Add and verify one in Settings/)).toBeInTheDocument();
    expect(within(picker).getAllByRole("option")).toHaveLength(1);
  });

  it("says which stage failed and what it said, and keeps the code as a reference", async () => {
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...running,
        state: "failed",
        message: "The review failed.",
        // The id and the label are different strings, so a screen that printed the id would fail this.
        failure: { stage: "static_analysis", code: "tool_timeout", message: "semgrep did not answer within 900 seconds." },
        stages: running.stages.map((s) => (s.stage === "static_analysis" ? { ...s, state: "failed" } : s)),
      }),
    });
    const text = await screen.findByText(/The review failed at/);
    // The stage and the message are what the run said; the code is the technical reference beside them.
    expect(text).toHaveTextContent("The review failed at Static analysis: semgrep did not answer within 900 seconds.");
    expect(text).not.toHaveTextContent("static_analysis:");
    expect(screen.getByText("tool_timeout")).toBeInTheDocument();
  });

  it("names no stage when the payload carries only a reason code", async () => {
    setup("/projects/p1/scans/s1", {
      "GET /v1/projects/p1/scans/s1/status": json(200, {
        ...running,
        state: "failed",
        message: "The review failed.",
        // An older payload: a reason code and a message, and no stage field at all.
        failure: { reason_code: "tool_timeout", message: "The analysis tool ran out of time." },
      }),
    });
    expect(await screen.findByText("The review failed: The analysis tool ran out of time.")).toBeInTheDocument();
    expect(screen.queryByText(/unnamed stage/)).toBeNull();
  });
});
