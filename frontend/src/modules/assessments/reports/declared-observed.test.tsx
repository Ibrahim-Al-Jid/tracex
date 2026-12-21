import { render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";
import reportBody from "./report-body.fixture.json";
import {
  PROVISIONAL_DECLARED_ITEMS_CURRENT,
  PROVISIONAL_OBSERVATION_NOTE,
  PROVISIONAL_OBSERVED,
  PROVISIONAL_REPORT_BODY,
  PROVISIONAL_REPORT_BODY_CURRENT,
  PROVISIONAL_SECTION_NOTE,
} from "./report-body.provisional.fixture";

/** The two keys the provisional body adds to a real report-3 body. Nothing else about that body moves. */
const PROVISIONAL_ONLY = ["declared", "observed"];

function setup(body: unknown) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method ?? "GET"} ${url}`;
    if (key === "GET /v1/session") return json(200, { account_id: "acc-1", csrf_token: "tok" });
    if (key === "GET /v1/projects/p1/scans/s1/report") return json(200, body);
    if (/^GET .*\/findings$/.test(key)) return json(200, { items: [], next_cursor: null, scan_state: "completed" });
    if (/^GET .*\/tools$/.test(key)) return json(200, { items: [] });
    throw new Error(`unexpected request ${key}`);
  });
  render(
    <AppProviders client={createApiClient(f as unknown as typeof fetch)} queryClient={createQueryClient()}>
      <RouterProvider router={createTestRouter("/projects/p1/reviews/s1")} />
    </AppProviders>,
  );
}

describe("the declared and observed sections (E1.4)", () => {
  it("is the real report-3 body plus exactly the two new sections", () => {
    const reportThreePart = Object.fromEntries(
      Object.entries(PROVISIONAL_REPORT_BODY).filter(([key]) => !PROVISIONAL_ONLY.includes(key)),
    );
    // Every field of the real body survives untouched, and the fixture adds the two sections and nothing else.
    expect(reportThreePart).toEqual(reportBody);
    expect(Object.keys(PROVISIONAL_REPORT_BODY).sort()).toEqual([...Object.keys(reportBody), ...PROVISIONAL_ONLY].sort());
  });

  it("renders the declared inputs and the observed summary from a body that carries them", async () => {
    setup(PROVISIONAL_REPORT_BODY);
    await screen.findByRole("heading", { name: "Review results" });

    // The inputs themselves, in the list a reader reads. The same names appear again in the provenance disclosure, which
    // is where the versions they were pinned as live, so this asks the list rather than the whole region.
    const inputs = within(screen.getByRole("list", { name: "Declared for this review" }));
    expect(inputs.getByText("OpenAPI contract")).toBeInTheDocument();
    expect(inputs.getByText("Imported observation")).toBeInTheDocument();
    expect(inputs.getByText("Internal policy")).toBeInTheDocument();
    expect(inputs.getByText("openapi.yaml")).toBeInTheDocument();
    expect(inputs.getByText("scan-2026-12-18.json")).toBeInTheDocument();
    expect(inputs.getByText("engineering-standards.md")).toBeInTheDocument();

    // The capture time is visible because it is a date a reader uses, and it is the only item that carries one.
    expect(inputs.getByText(/Captured/)).toBeInTheDocument();

    const observed = screen.getByRole("region", { name: "Observed" });
    expect(within(observed).getByText(/0 findings across 2 scopes/)).toBeInTheDocument();
    // Observed points at the findings instead of listing them a second time.
    expect(within(observed).getByText(/listed below rather than repeated here/)).toBeInTheDocument();
  });

  it("renders the section note and the item note exactly as the body supplies them", async () => {
    setup(PROVISIONAL_REPORT_BODY);
    await screen.findByRole("heading", { name: "Review results" });

    expect(screen.getByText(PROVISIONAL_SECTION_NOTE)).toBeInTheDocument();
    expect(screen.getByText(PROVISIONAL_OBSERVATION_NOTE)).toBeInTheDocument();
    // One item is stale and the other two are not, so exactly one marker is on the section.
    expect(within(screen.getByRole("region", { name: "Declared" })).getAllByText("Stale")).toHaveLength(1);
  });

  it("renders no note of its own when the body supplies none", async () => {
    setup(PROVISIONAL_REPORT_BODY_CURRENT);
    await screen.findByRole("heading", { name: "Review results" });

    // The sections are still there and the inputs are still named: nothing stale is not nothing declared.
    expect(
      within(screen.getByRole("list", { name: "Declared for this review" })).getByText("openapi.yaml"),
    ).toBeInTheDocument();
    expect(screen.queryByText(PROVISIONAL_SECTION_NOTE)).not.toBeInTheDocument();
    expect(screen.queryByText("Stale")).not.toBeInTheDocument();
  });

  it("shows the note the body sends even when the flags disagree, and never recomputes it", async () => {
    // Every item says current and the section flag says current, but the body still sends a note. The body wins: this
    // screen has no grounds to overrule the server about which version its own review read.
    setup({
      ...reportBody,
      declared: { items: PROVISIONAL_DECLARED_ITEMS_CURRENT, stale: false, note: PROVISIONAL_SECTION_NOTE },
      observed: PROVISIONAL_OBSERVED,
    });
    await screen.findByRole("heading", { name: "Review results" });

    expect(screen.getByText(PROVISIONAL_SECTION_NOTE)).toBeInTheDocument();
    expect(screen.queryByText("Stale")).not.toBeInTheDocument();
  });

  it("says the report predates the sections when the body has none, and does not render them empty", async () => {
    setup(reportBody);
    await screen.findByRole("heading", { name: "Review results" });

    // The owner's wording, spelled out here rather than imported, so rewording the component fails this test instead of
    // moving both sides together. Dropping "declared inputs" off the end is the change it is meant to catch.
    const sentence = "This report predates the declared and observed sections, so it lists no declared inputs.";
    const shown = screen.getByText(sentence);
    expect(shown.textContent).toBe(sentence);
    // One sentence and nothing else: no heading, no second paragraph, no own phrasing.
    expect(shown.children).toHaveLength(0);

    // The failure this guards: an empty section that reads as "nothing was declared" or as a clean result.
    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Observed" })).not.toBeInTheDocument();
    expect(screen.queryByText(/No inputs were declared/)).not.toBeInTheDocument();
  });

  it("tells a review that declared nothing apart from a report that never recorded it", async () => {
    setup({ ...reportBody, declared: { items: [], stale: false, note: null }, observed: PROVISIONAL_OBSERVED });
    await screen.findByRole("heading", { name: "Review results" });

    expect(within(screen.getByRole("region", { name: "Declared" })).getByText("No inputs were declared for this review.")).toBeInTheDocument();
    // The two states most likely to be collapsed by a later change: this one must not borrow the legacy sentence.
    expect(screen.queryByText(/predates the declared and observed sections/)).not.toBeInTheDocument();
  });

  it("treats a body that does not state whether an input is stale as unreadable, not as current", async () => {
    // No `stale` on the item. Defaulting it to false would be this screen deciding staleness, which is the server's.
    setup({
      ...reportBody,
      declared: { items: [{ kind: "policy", label: "engineering-standards.md", note: null }], stale: false, note: null },
    });
    await screen.findByRole("heading", { name: "Review results" });

    // The same shape as the legacy test: the literal is spelled out here, the element must match it exactly, and it must
    // have no children. The sentence claims only that the section could not be displayed, because a body we cannot parse
    // tells us nothing about what it declares.
    const unreadable = "This report has a declared section that couldn't be displayed.";
    const shown = screen.getByText(unreadable);
    expect(shown.textContent).toBe(unreadable);
    expect(shown.children).toHaveLength(0);
    // Three states stay three: the unreadable case must not borrow the legacy sentence.
    expect(screen.queryByText(/predates the declared and observed sections/)).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    expect(screen.queryByText("engineering-standards.md")).not.toBeInTheDocument();
  });

  it("keeps the identifiers it is given in provenance rather than in prose", async () => {
    setup(PROVISIONAL_REPORT_BODY);
    await screen.findByRole("heading", { name: "Review results" });

    // A scope id and an artifact version id are both UUIDs on a real report. Neither may reach the page face.
    for (const identifier of [...PROVISIONAL_OBSERVED.scope_ids, "e7f8a9b0-5555-4e6f-8a71-0000000000b1"]) {
      const shown = screen.getByText(identifier);
      expect(shown.closest("details")).not.toBeNull();
    }
  });
});
