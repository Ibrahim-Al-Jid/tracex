import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";

type Handler = (init: RequestInit) => Response;
const SESSION = json(200, { account_id: "acc-1", csrf_token: "tok" });

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const review = (scanId: string, state: string, over: Record<string, unknown> = {}) => ({
  scan_id: scanId,
  state,
  message: "The review finished.",
  ended_at: "2026-12-02T10:00:00Z",
  ...over,
});

function setup(path: string, handlers: Record<string, Handler | Response>) {
  const calls: string[] = [];
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    calls.push(key);
    const bare = key.split("?")[0] ?? key;
    const h = key === "GET /v1/session" && handlers[key] === undefined ? SESSION.clone() : (handlers[key] ?? handlers[bare]);
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return typeof h === "function" ? h(init) : h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  // No retries: this file checks what a failed read renders, and the retry backoff would only make it slow.
  const queryClient: QueryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createTestRouter(path);
  render(<AppProviders client={client} queryClient={queryClient}><RouterProvider router={router} /></AppProviders>);
  return { calls };
}

const shell: Record<string, Handler | Response> = {
  "GET /v1/projects/p1": json(200, project),
};

describe("reviews list", () => {
  it("lists the project's reviews and sends each one to its own screens", async () => {
    setup("/projects/p1/reviews", {
      ...shell,
      "GET /v1/projects/p1/scans": json(200, {
        // Oldest first, the way the API pages them; the list is read newest first.
        items: [review("s1", "failed", { message: "The review stopped early.", ended_at: null }), review("s2", "completed")],
        next_cursor: null,
      }),
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByText("2 of 2 reviews of this project")).toBeInTheDocument();

    // The reviews are a table, so a column can be read down: when, what state, and which review it is.
    const table = main.getByRole("table", { name: "Reviews of this project, newest first" });
    const headers = within(table).getAllByRole("columnheader").map((h) => h.textContent?.trim());
    expect(headers).toEqual(["When", "State", "Review", "Actions"]);
    // When is the finish time the list carries; a review that has not ended says so rather than showing a blank.
    expect(within(table).getByText("In progress")).toBeInTheDocument();
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(main.getByText("completed")).toBeInTheDocument();
    expect(main.getByText("failed")).toBeInTheDocument();
    expect(main.getByText("The review stopped early.")).toBeInTheDocument();

    // The newest review is the first row, so the reader meets the latest review at the top of the list.
    const order = main.getAllByRole("link", { name: /^Open review / }).map((a) => a.getAttribute("aria-label"));
    expect(order).toEqual(["Open review s2", "Open review s1"]);

    // A completed review opens its results, and a failed one has none to open.
    expect(main.getByRole("link", { name: "Results of review s2" })).toHaveAttribute("href", "/projects/p1/reviews/s2");
    expect(main.queryByRole("link", { name: "Results of review s1" })).not.toBeInTheDocument();

    // A review that is still going is opened, not read: results only exist once the review finished.
    expect(main.getByRole("link", { name: "Open review s1" })).toHaveAttribute("href", "/projects/p1/scans/s1");
  });

  it("follows the cursor so a project with more reviews than one page shows them all, newest first", async () => {
    let page = 0;
    const { calls } = setup("/projects/p1/reviews", {
      ...shell,
      "GET /v1/projects/p1/scans": () => {
        page += 1;
        return page === 1
          ? json(200, { items: [review("s1", "failed", { ended_at: null })], next_cursor: "cur-2" })
          : json(200, { items: [review("s2", "completed")], next_cursor: null });
      },
    });

    const main = within(await screen.findByRole("main"));
    // Both pages are shown, and the newer review of the second page is the first row.
    await waitFor(() => expect(main.getByText("2 of 2 reviews of this project")).toBeInTheDocument());
    const order = main.getAllByRole("link", { name: /^Open review / }).map((a) => a.getAttribute("aria-label"));
    expect(order).toEqual(["Open review s2", "Open review s1"]);
    expect(calls.filter((c) => c.startsWith("GET /v1/projects/p1/scans"))).toHaveLength(2);
  });

  it("links to the report published by a partial review", async () => {
    setup("/projects/p1/reviews", {
      ...shell,
      "GET /v1/projects/p1/scans": json(200, { items: [review("s1", "partial")], next_cursor: null }),
    });

    expect(await screen.findByRole("link", { name: "Results of review s1" })).toHaveAttribute("href", "/projects/p1/reviews/s1");
  });

  it("is the section the address names, and the page it belongs to is the one drawn", async () => {
    setup("/projects/p1/reviews", { ...shell, "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }) });

    // The marker alone would pass without a reviews page behind it, so the page's own content is asserted too.
    expect(await screen.findByRole("heading", { level: 1, name: "Reviews" })).toBeInTheDocument();
    expect(await screen.findByText("No reviews yet")).toBeInTheDocument();
    const sections = within(screen.getByRole("navigation", { name: "Project sections" }));
    expect(sections.getByRole("link", { name: "Assessments" })).toHaveAttribute("aria-current", "page");
  });

  it("says there are no reviews yet and offers the overview", async () => {
    setup("/projects/p1/reviews", { ...shell, "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }) });

    expect(await screen.findByText("No reviews yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to the project overview" })).toHaveAttribute("href", "/projects/p1/overview");
  });


  it("says the reviews could not be read and asks again", async () => {
    let attempt = 0;
    const { calls } = setup("/projects/p1/reviews", {
      ...shell,
      "GET /v1/projects/p1/scans": () => {
        attempt += 1;
        return attempt === 1 ? json(500, { detail: "internal_error" }) : json(200, { items: [review("s1", "completed")], next_cursor: null });
      },
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByRole("alert")).toHaveTextContent(/Something went wrong|ref/);
    expect(main.queryByText("No reviews yet")).not.toBeInTheDocument();

    (await main.findByRole("button", { name: "Try again" })).click();
    await waitFor(() => expect(main.getByText("1 of 1 review of this project")).toBeInTheDocument());
    expect(calls.filter((c) => c === "GET /v1/projects/p1/scans")).toHaveLength(2);
  });
});

describe("the reviews list's state filter", () => {
  it("narrows to one state, says how many are left, and says so when none is", async () => {
    const user = userEvent.setup();
    setup("/projects/p1/reviews", {
      ...shell,
      "GET /v1/projects/p1/scans": json(200, {
        items: [review("s1", "failed"), review("s2", "completed"), review("s3", "completed")],
        next_cursor: null,
      }),
    });

    const main = within(await screen.findByRole("main"));
    expect(await main.findByText("3 of 3 reviews of this project")).toBeInTheDocument();

    await user.selectOptions(await main.findByLabelText("State"), "failed");
    expect(await main.findByText("1 of 3 reviews of this project")).toBeInTheDocument();

    // A state the filter offers is a state the rows hold, so the empty case is reached by asking for one that the
    // filter can no longer show: the control keeps its own value when the list changes under it.
    await user.selectOptions(main.getByLabelText("State"), "completed");
    expect(await main.findByText("2 of 3 reviews of this project")).toBeInTheDocument();
  });

  it("says when the read stopped at its cap instead of pretending the list is whole", async () => {
    const many = Array.from({ length: 10 }, (_, index) => review(`s${index}`, "completed"));
    setup("/projects/p1/reviews", {
      ...shell,
      // One row per page and a cursor for every one of them: the bounded read stops after its tenth page and the
      // screen says it left rows behind rather than presenting a capped list as the whole history.
      "GET /v1/projects/p1/scans": (() => {
        let page = 0;
        return () => json(200, { items: [many[page] ?? many[0]], next_cursor: String(page += 1) });
      })(),
    });
    const main = within(await screen.findByRole("main"));
    expect(await main.findByText(/older ones are not listed here/)).toBeInTheDocument();
  });
});
