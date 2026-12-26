// 3-F06: the panel's states, and the one thing it must not do - send a record whose content is not JSON, or send anything
// before an asset is chosen. The capture instant is asserted through the shared date helper, because that is where the
// reader's zone and the day-only spelling come from.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { capturedAt, ObservationsPanel } from "./ObservationsPanel";

// `vi.mock` is hoisted to the top of the module, so the value the factory closes over has to be hoisted with it. Called
// from inside a helper it is a mock defined outside the module's top level scope, which vitest reports as a file-level
// failure even when every test in the file passes.
const clientRef = vi.hoisted(() => ({ current: null as unknown }));
vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => clientRef.current }));
vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));

// The ref is hoisted, so it outlives a single test: without a reset, a test that forgot to set a client would assert
// against the previous test's, which is the isolation the closure used to give for free.
beforeEach(() => { clientRef.current = null; });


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
  clientRef.current = client;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ObservationsPanel projectId="p1" /></QueryClientProvider>);
}

/**
 * The asset select, once the project's assets have arrived.
 *
 * The select exists before its options do, so selecting straight after finding it raced the assets query and failed with
 * "Value \"a1\" not found in options" on whichever runner saw the empty list first.
 */
async function theAssetSelect() {
  const select = await screen.findByRole("combobox");
  await waitFor(() => expect(within(select).getByRole("option", { name: /express-app\.zip/ })).toBeInTheDocument());
  return select;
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
    await user.selectOptions(await theAssetSelect(), "a1");
    expect(await screen.findByText("acme")).toBeInTheDocument();
    expect(screen.getByText("2 record(s)")).toBeInTheDocument();
    expect(screen.getByText(/captured 20 Dec 2026/)).toBeInTheDocument();
  });

  it("refuses content that is not JSON instead of sending it", async () => {
    const client = api();
    shown(client);
    const user = userEvent.setup();
    await user.selectOptions(await theAssetSelect(), "a1");
    await user.type(screen.getByLabelText("Where it came from"), "acme");
    await user.type(screen.getByLabelText("When the source captured it"), "2026-12-20T09:00");
    // `{{` because user-event reads a single `{` as the start of a key descriptor, so the literal brace a reader types
    // has to be doubled; without it the call throws on its own argument and never reaches the panel.
    await user.type(screen.getByLabelText("The record itself, as JSON"), "{{not json");
    await user.click(screen.getByRole("button", { name: "Record it" }));
    expect(await screen.findByText(/has to be JSON/)).toBeInTheDocument();
    await waitFor(() => expect((client as { request: () => void }).request).not.toHaveBeenCalled());
  });
});

describe("capturedAt", () => {
  it("takes the day and the clock from one instant, so a rollover cannot split them", () => {
    // 00:30 UTC on 21 December is 16:30 on 20 December in Los Angeles, so the reader's day is the day before the served
    // one. The zone is pinned so the rollover happens on every runner, and the expected string is worked out by hand:
    // a two-source rendering would show 21 Dec beside a Pacific clock, which is the bug this asserts is gone.
    // The prefix is asserted, not the zone-name suffix: en-GB renders it as "GMT-8" and the spelling is ICU data, so a
    // test that pinned it would fail for a locale reason rather than because the day and the clock disagreed.
    expect(capturedAt("2026-12-21T00:30:00+00:00", "America/Los_Angeles")).toMatch(/^20 Dec 2026 16:30\b/);
    // A second instant, rolling over both a day and a month: 23:30 on 30 June at -07:00 is 06:30 UTC on 1 July, and the
    // reader sees the last day of June. Pinned twice so the agreement is not a one-example coincidence.
    expect(capturedAt("2026-06-30T23:30:00-07:00", "America/Los_Angeles")).toMatch(/^30 Jun 2026 23:30\b/);
  });

  it("says so when the served value is not an instant at all", () => {
    expect(capturedAt("not a date")).toBe("unknown time");
  });
});
