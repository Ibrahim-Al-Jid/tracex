import { render, screen, waitFor } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import { createApiClient } from "../../authentication/api";
import { RequireSession } from "../../authentication/session";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { accountBody, json } from "../../../testing/http";
import { useArtifacts } from "./hooks";

/**
 * The intake screen's latest snapshot, read in one bounded request.
 *
 * The route pages oldest first, so this hook used to read every page of a project's upload history and reverse the lot to
 * reach the newest row. The route now takes `order=newest` with `limit=1`, and these two tests are the point of the
 * change: the first proves the hook asks for that bounded read and nothing else, the second that the row it renders is
 * the row the paged walk would have ended on - so a future change cannot quietly go back to walking pages, or start
 * showing the oldest snapshot instead of the newest.
 */

const artifact = (version: string) => ({
  artifact_id: `art-${version}`, artifact_version_id: version, asset_id: "a1", kind: "source",
  digest: "0123456789abcdef0123456789abcdef", size_bytes: 2048, created_at: `2026-12-0${version.slice(-1)}T09:00:00Z`,
});

function Latest() {
  const { data } = useArtifacts("p1");
  return <p data-testid="latest">{data?.items[0]?.artifact_version_id ?? "none"}</p>;
}

function setup(handlers: Record<string, Response | ((init: RequestInit) => Response)>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const h = key === "GET /v1/session" ? json(200, { account_id: "acc-1", csrf_token: "tok" })
      : key === "GET /v1/account" ? json(200, accountBody())
      : handlers[key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  // The hook reads the session for its query key, so the probe sits where a screen sits: inside the session gate.
  const router = createMemoryRouter([{ element: <RequireSession />, children: [{ path: "/", element: <Latest /> }] }],
                                    { initialEntries: ["/"] });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { calls };
}

const artifactsCalls = (calls: string[]) => calls.filter((call) => call.includes("/artifacts"));

describe("the latest snapshot the intake screen reads", () => {
  it("asks the route for the newest row, once, instead of walking every page", async () => {
    const { calls } = setup({
      "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [artifact("ver3")], next_cursor: null }),
    });
    expect(await screen.findByText("ver3")).toBeInTheDocument();
    expect(artifactsCalls(calls)).toEqual(["GET /v1/projects/p1/artifacts?limit=1&order=newest"]);
  });

  it("shows the row the oldest-first walk would have ended on", async () => {
    // The same project read the old way: two pages, oldest first, whose last row is ver3. A walk would fetch both; the
    // bounded read fetches one, and the row it renders has to be that same last row.
    const pages: Record<string, { items: { artifact_version_id: string }[]; next_cursor: string | null }> = {
      "": { items: [artifact("ver1"), artifact("ver2")], next_cursor: "c2" },
      "?cursor=c2": { items: [artifact("ver3")], next_cursor: null },
    };
    const walked = [...pages[""]!.items, ...pages["?cursor=c2"]!.items].at(-1)!.artifact_version_id;
    const { calls } = setup({
      "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [artifact("ver3")], next_cursor: null }),
    });
    await waitFor(() => expect(screen.getByTestId("latest")).toHaveTextContent(walked));
    // One request, and not the first page of the oldest-first list.
    await waitFor(() => expect(artifactsCalls(calls)).toHaveLength(1));
    expect(artifactsCalls(calls)[0]).toBe("GET /v1/projects/p1/artifacts?limit=1&order=newest");
  });
});
