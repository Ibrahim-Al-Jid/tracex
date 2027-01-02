import { QueryClient } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

type Handler = (init: RequestInit) => Response;
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const scan = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: null };
const DIGEST = "9f2c".repeat(16);
const evidence = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  source_kind: "repository_file",
  locator: { path: "server/app.js", start_line: 6, end_line: 9 },
  content_digest: DIGEST,
  ...over,
});

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    // A paged request carries its cursor in the query, so a handler is keyed by the path without it.
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls, router };
}

/** The shell every evidence screen needs: the project it belongs to and its reviews. */
const shell = (): Record<string, Handler | Response> => ({
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [scan], next_cursor: null }),
});

describe("evidence explorer", () => {
  it("lists the review's evidence with its locator and a shortened digest", async () => {
    setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, {
        items: [evidence("e1"), evidence("e2", { source_kind: "package_manifest", locator: { path: "package.json", package: "lodash" } })],
        next_cursor: null,
      }),
    });

    expect(await screen.findByText("server/app.js, lines 6-9")).toBeInTheDocument();
    // The source kind is named on the row and offered in the filter beside it, so the row is the one that has to carry
    // it: the filter is the control, not the record.
    const list = screen.getByRole("list", { name: "Evidence records" });
    expect(within(list).getByText("repository_file")).toBeInTheDocument();
    expect(within(list).getByText("package_manifest")).toBeInTheDocument();
    expect(await screen.findByText("package.json (package: lodash)")).toBeInTheDocument();
    // The list shows a fingerprint, not the whole digest: the full one is read when a row is opened. The contract does
    // not name the digest algorithm, so the screen does not claim one. Hovering a fingerprint gives the whole value, the
    // way the report card does, without opening the row.
    const fingerprints = screen.getAllByText(`${DIGEST.slice(0, 12)}…`);
    expect(fingerprints).toHaveLength(2);
    for (const fingerprint of fingerprints) expect(fingerprint).toHaveAttribute("title", DIGEST);
  });

  it("opens a row from its own route and shows the stored digest in full", async () => {
    const user = userEvent.setup();
    const { calls } = setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, { items: [evidence("e1")], next_cursor: null }),
      "GET /v1/projects/p1/scans/s1/evidence/e1": json(200, evidence("e1")),
    });

    await user.click(await screen.findByRole("button", { name: "Open evidence e1" }));

    const panel = await screen.findByRole("region", { name: "Selected evidence" });
    expect(await screen.findByText(DIGEST)).toBeInTheDocument();
    expect(panel).toHaveTextContent("repository_file");
    expect(panel).toHaveTextContent("Evidence id");
    expect(calls).toContain("GET /v1/projects/p1/scans/s1/evidence/e1");
  });

  it("loads the next page with the cursor the first page answered", async () => {
    let page = 0;
    const { calls } = setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": () => {
        page += 1;
        return page === 1
          ? json(200, { items: [evidence("e1")], next_cursor: "cur-2" })
          : json(200, { items: [evidence("e2", { locator: { path: "README.md", start_line: 1 } })], next_cursor: null });
      },
    });

    expect(await screen.findByText("server/app.js, lines 6-9")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Load more evidence" }));

    expect(await screen.findByText("README.md, line 1")).toBeInTheDocument();
    expect(calls.filter((c) => c.includes("/evidence?cursor=cur-2"))).toHaveLength(1);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Load more evidence" })).not.toBeInTheDocument());
  });

  it("says so when a row does not belong to the review", async () => {
    const user = userEvent.setup();
    setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, { items: [evidence("e1")], next_cursor: null }),
      "GET /v1/projects/p1/scans/s1/evidence/e1": json(404, { detail: "evidence_not_found" }),
    });

    await user.click(await screen.findByRole("button", { name: "Open evidence e1" }));

    expect(await screen.findByRole("status")).toHaveTextContent("This evidence row does not belong to this review.");
  });

  it("says the evidence could not be read and asks again", async () => {
    let attempt = 0;
    const { calls } = setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": () => {
        attempt += 1;
        return attempt === 1
          ? json(500, { detail: "internal_error" })
          : json(200, { items: [evidence("e1")], next_cursor: null });
      },
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByRole("alert")).toHaveTextContent(/Something went wrong|ref/);
    expect(main.queryByText(/stored no evidence/)).not.toBeInTheDocument();

    fireEvent.click(await main.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(main.queryByRole("alert")).not.toBeInTheDocument());
    expect(calls.filter((c) => c.startsWith("GET /v1/projects/p1/scans/s1/evidence"))).toHaveLength(2);
  });

  it("says a review stored no evidence", async () => {
    setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, { items: [], next_cursor: null }),
    });

    expect(await screen.findByText("This review stored no evidence rows.")).toBeInTheDocument();
  });

  it("explains that there is nothing to explore when the project has no reviews", async () => {
    setup("/projects/p1/evidence", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
    });

    expect(await screen.findByText("This project has no reviews yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the project overview" })).toHaveAttribute("href", "/projects/p1/overview");
  });

  it("prints a locator as the review wrote it, keys this screen does not know included", async () => {
    setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, {
        items: [evidence("e1", { locator: { path: "a.js", custom_key: "x", start_line: 2 } })],
        next_cursor: null,
      }),
    });

    expect(await screen.findByText("a.js, line 2 (custom_key: x)")).toBeInTheDocument();
  });

  it("names the review it is reading exactly as the selector names it", async () => {
    // Two reviews, oldest first as the API returns them. The newest is what the screen reads without a choice.
    const older = { scan_id: "s1", state: "completed", message: "The review finished.", ended_at: "2026-11-20T10:00:00Z" };
    const newer = { scan_id: "s2", state: "partial", message: "The review finished with skips.", ended_at: "2026-12-01T10:00:00Z" };
    setup("/projects/p1/evidence", {
      "GET /v1/projects/p1": json(200, project),
      "GET /v1/projects/p1/scans": json(200, { items: [older, newer], next_cursor: null }),
      "GET /v1/projects/p1/scans/s2/evidence": json(200, { items: [evidence("e1")], next_cursor: null }),
    });

    const picker = (await screen.findByLabelText("Review")) as HTMLSelectElement;
    const chosen = picker.selectedOptions[0]?.textContent ?? "";
    expect(chosen).toBe("Latest review · partial");
    // One review, one name: the line under the heading uses the words the selector offers, not a second name for it.
    const line = await screen.findByText(/loaded$/);
    expect(line.textContent).toBe(`${chosen} · 1 row loaded`);
    expect(line.textContent).not.toContain("This review");
  });
});

describe("copying evidence", () => {
  it("copies the locator, and says so plainly when the browser refuses the copy", async () => {
    const user = userEvent.setup();
    const write = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText: write }, configurable: true });
    setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, { items: [evidence("e1")], next_cursor: null }),
      "GET /v1/projects/p1/scans/s1/evidence/e1": json(200, evidence("e1")),
    });

    await user.click(await screen.findByRole("button", { name: "Open evidence e1" }));
    await user.click(await screen.findByRole("button", { name: "Copy locator" }));
    expect(write).toHaveBeenCalledWith("server/app.js, lines 6-9");
    expect(await screen.findByText("Copied the locator.")).toBeInTheDocument();

    write.mockRejectedValueOnce(new Error("blocked"));
    await user.click(screen.getByRole("button", { name: "Copy digest" }));
    expect(await screen.findByText(/would not let the page copy the digest/)).toBeInTheDocument();
    // Why there is no code here, said once, rather than a pane that pretends the source is missing.
    expect(screen.getByText(/no code to show here/)).toBeInTheDocument();
  });
});

describe("the evidence search", () => {
  it("narrows by locator and by source kind, and says how many rows it searched", async () => {
    const user = userEvent.setup();
    setup("/projects/p1/evidence", {
      ...shell(),
      "GET /v1/projects/p1/scans/s1/evidence": json(200, {
        items: [
          evidence("e1"),
          evidence("e2", { source_kind: "package_manifest", locator: { path: "package.json", package: "lodash" } }),
        ],
        next_cursor: null,
      }),
    });

    const list = await screen.findByRole("list", { name: "Evidence records" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);

    // The search is over what the pages hold, and the control says so: two loaded rows, one of them a manifest.
    await user.type(screen.getByLabelText("Search a locator"), "package.json");
    expect(within(screen.getByRole("list", { name: "Evidence records" })).getAllByRole("listitem")).toHaveLength(1);

    await user.clear(screen.getByLabelText("Search a locator"));
    await user.selectOptions(screen.getByLabelText("Source"), "repository_file");
    expect(within(screen.getByRole("list", { name: "Evidence records" })).getAllByRole("listitem")).toHaveLength(1);

    // Nothing matches: the list says which rows it searched rather than looking like an empty review.
    await user.type(screen.getByLabelText("Search a locator"), "nothing-here");
    expect(screen.getByText(/No evidence in the 2 loaded rows matches that/)).toBeInTheDocument();
  });
});
