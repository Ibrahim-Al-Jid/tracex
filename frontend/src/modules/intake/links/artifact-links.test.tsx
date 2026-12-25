// 3-F08: the panel writes a link and lists what the project holds, and the states a reader meets on the way are what
// these tests pin: the empty list, the refusal, and a mismatch rendered with its reason rather than as a failure.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { ArtifactLinks } from "./ArtifactLinks";

const LEFT = "11111111-1111-4111-8111-111111111111";
const RIGHT = "22222222-2222-4222-8222-222222222222";
const DIGEST = "a".repeat(64);

/** A call the panel makes, typed as a function: `vi.fn` will not take `unknown` as a stand-in implementation. */
type Call = (...args: unknown[]) => unknown;

function client(get: Call, post: Call = vi.fn()) {
  return { get: vi.fn(get), post: vi.fn(post), request: vi.fn(post), sessionSignal: undefined } as never;
}

function shown(ui: (props: { projectId: string }) => React.ReactElement, api: unknown) {
  vi.mock("../../../shared/api/useApiClient", () => ({ useApiClient: () => api }));
  vi.mock("../../authentication", () => ({ useSession: () => ({ account_id: "acc-1" }) }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui({ projectId: "p1" })}</QueryClientProvider>);
}

describe("ArtifactLinks", () => {
  it("says the list is empty rather than showing nothing at all", async () => {
    const api = client(() => Promise.resolve({ items: [], next_cursor: null }));
    shown(ArtifactLinks, api);
    expect(await screen.findByText("No links yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record the link" })).toBeDisabled();
  });

  it("lists a mismatch with the reason the server stored", async () => {
    const api = client(() =>
      Promise.resolve({
        items: [{
          id: "l1", left_artifact_version_id: LEFT, right_artifact_version_id: RIGHT,
          left_digest: DIGEST, right_digest: DIGEST, state: "mismatch",
          relation: "references", reason: "left digest does not match the stored version",
          created_at: "2026-12-25T10:00:00Z",
        }],
        next_cursor: null,
      }),
    );
    shown(ArtifactLinks, api);
    expect(await screen.findByText(LEFT)).toBeInTheDocument();
    expect(screen.getByText("mismatch")).toBeInTheDocument();
    expect(screen.getByText("left digest does not match the stored version")).toBeInTheDocument();
  });

  it("refuses a digest that cannot be one, before any request", async () => {
    const request = vi.fn();
    const api = client(() => Promise.resolve({ items: [], next_cursor: null }), request);
    shown(ArtifactLinks, api);
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("The version that does the referring"), LEFT);
    await user.type(screen.getByLabelText("The referring version's SHA-256, as you believe it to be"), "nope");
    expect(screen.getByText("A digest is 64 lowercase hexadecimal characters.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Record the link" }));
    await waitFor(() => expect(request).not.toHaveBeenCalled());
  });
});
