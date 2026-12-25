// 3-F06: the panel's states, and the one thing it must not do - send a record whose content is not JSON, or send anything
// before an asset is chosen. The capture instant is asserted through the shared date helper, because that is where the
// reader's zone and the day-only spelling come from.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { capturedAt, ObservationsPanel } from "./ObservationsPanel";

const asset = { id: "a1", identifier: "express-app.zip", kind: "source", exposure: "unknown", criticality: "unknown" };

function api(overrides: { observations?: unknown; assets?: unknown } = {}) {
  const get = vi.fn((path: string) => {
    if (path.includes("/assets") && !path.includes("/observations")) {
      return Promise.resolve(overrides.assets ?? { items: [asset], next_cursor: null });
    }
    return Promise.resolve(overrides.observations ?? { items: [], next_cursor: null });
  });
  return { get, request: vi.fn(), sessionSignal: undefined } as never;
}

function shown(client: unknown) {
  vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => client }));
  vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ObservationsPanel projectId="p1" /></QueryClientProvider>);
}

describe("ObservationsPanel", () => {
  it("asks for an asset before anything else", async () => {
    shown(api());
    expect(await screen.findByText("Choose an asset first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record it" })).toBeDisabled();
  });

  it("lists what was recorded for the chosen asset, with the capture instant", async () => {
    const client = api({ observations: { items: [{ id: "o1", source: "acme", captured_at: "2026-12-20T09:00:00Z",
                                                   environment: "production", record_count: 2, created_at: null }],
                                          next_cursor: null } });
    shown(client);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByRole("combobox"), "a1");
    expect(await screen.findByText("acme")).toBeInTheDocument();
    expect(screen.getByText("2 record(s)")).toBeInTheDocument();
    expect(screen.getByText(/captured 20 Dec 2026/)).toBeInTheDocument();
  });

  it("refuses content that is not JSON instead of sending it", async () => {
    const client = api();
    shown(client);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByRole("combobox"), "a1");
    await user.type(screen.getByLabelText("Where it came from"), "acme");
    await user.type(screen.getByLabelText("When the source captured it"), "2026-12-20T09:00");
    await user.type(screen.getByLabelText("The record itself, as JSON"), "{not json");
    await user.click(screen.getByRole("button", { name: "Record it" }));
    expect(await screen.findByText(/has to be JSON/)).toBeInTheDocument();
    await waitFor(() => expect((client as { request: () => void }).request).not.toHaveBeenCalled());
  });
});

describe("capturedAt", () => {
  it("takes the day and the clock from one instant, so a rollover cannot split them", () => {
    // 23:30 at a +14:00 offset is 09:30 UTC on the same date, and a reader west of UTC sees the previous day. Both
    // halves have to come from the same Date in the same zone: the failure this guards is a day from one calendar beside
    // a clock from another, which reads as a correct instant and is not one.
    const iso = "2026-12-20T23:30:00+14:00";
    const at = new Date(iso);
    const day = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" }).format(at);
    const clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZoneName: "short" })
      .format(at);
    expect(capturedAt(iso)).toBe(`${day} ${clock}`);
  });

  it("says so when the served value is not an instant at all", () => {
    expect(capturedAt("not a date")).toBe("unknown time");
  });
});
