import { render, screen, within } from "@testing-library/react";
import { RouterProvider } from "react-router";
import { createApiClient } from "../../authentication/api";
import { AppProviders, createQueryClient } from "../../../app/providers/providers";
import { createTestRouter } from "../../../app/router/router.eager";
import { json } from "../../../testing/http";
import reportBody from "./report-body.fixture.json";
import {
  DECLARED_STALE_NOTE,
  OBSERVED_NOTE,
  PREDATES_SECTIONS_SENTENCE,
  REPORT_FOUR_KEYS,
  REPORT_PREDATES_SECTIONS,
  REPORT_THREE_BODY,
  REPORT_WITH_DECLARED_ITEMS,
  REPORT_WITH_NOTHING_DECLARED,
} from "./report-bodies.fixture";

const NO_INPUTS = "No inputs were declared for this review.";
const UNREADABLE = "This report has a declared section that couldn't be displayed.";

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

/** How many times a reader sees a sentence on the page. The count is the assertion: once is a statement, twice is a bug. */
const timesShown = (sentence: string) => screen.queryAllByText(sentence).length;

describe("the declared and observed sections (E1.4)", () => {
  it("holds the report-3 base equal to the real fixture minus the four keys report-4 adds", () => {
    // The fixture is what the projection writes today, which is report-4. The base is that body with the four keys
    // report-4 adds removed and the version put back, which is what a body stored before them looks like when served.
    const reportThree: Record<string, unknown> = { ...reportBody };
    for (const key of REPORT_FOUR_KEYS) delete reportThree[key];
    reportThree.schema_version = "report-3";
    expect(reportBody.schema_version).toBe("report-4");
    expect(reportThree).toEqual(REPORT_THREE_BODY);
    // Exactly those four keys and no others: a fifth would be a change the base has not caught up with, and the base
    // itself must carry none of them, or every body built from it would claim a section it does not have.
    expect(Object.keys(reportBody).sort()).toEqual([...Object.keys(REPORT_THREE_BODY), ...REPORT_FOUR_KEYS].sort());
    for (const key of REPORT_FOUR_KEYS) expect(Object.hasOwn(REPORT_THREE_BODY, key)).toBe(false);
    // The report-4 body adds the two sections and changes the version, and touches nothing else.
    expect(Object.keys(REPORT_WITH_DECLARED_ITEMS).sort()).toEqual(
      [...Object.keys(REPORT_THREE_BODY), "declared", "observed"].sort(),
    );
    // The only body that carries the predates sentence is the one the read path adds it to.
    expect(REPORT_PREDATES_SECTIONS.limitations).toEqual([...reportBody.limitations, PREDATES_SECTIONS_SENTENCE]);
    expect(REPORT_WITH_DECLARED_ITEMS.limitations).toEqual(reportBody.limitations);
    expect(REPORT_WITH_NOTHING_DECLARED.limitations).toEqual(reportBody.limitations);
  });

  it("says the report predates the sections exactly once on a stored report-3 body, and adds nothing itself", async () => {
    setup(REPORT_PREDATES_SECTIONS);
    await screen.findByRole("heading", { name: "Review results" });

    // The server put that sentence in limitations and the summary renders it. The section component must not repeat it.
    expect(timesShown(PREDATES_SECTIONS_SENTENCE)).toBe(1);
    // And it renders no section, no empty section and no state of its own.
    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Observed" })).not.toBeInTheDocument();
    expect(screen.queryByText(NO_INPUTS)).not.toBeInTheDocument();
  });

  it("says it zero times on a report-4 body that declared three things, and renders them", async () => {
    setup(REPORT_WITH_DECLARED_ITEMS);
    await screen.findByRole("heading", { name: "Review results" });

    expect(timesShown(PREDATES_SECTIONS_SENTENCE)).toBe(0);

    const inputs = within(screen.getByRole("list", { name: "Declared for this review" }));
    expect(inputs.getByText("OpenAPI contract")).toBeInTheDocument();
    expect(inputs.getByText("Imported observation")).toBeInTheDocument();
    expect(inputs.getByText("Internal policy")).toBeInTheDocument();
    expect(inputs.getByText("openapi.yaml")).toBeInTheDocument();
    expect(inputs.getByText("scan-2026-12-18.json")).toBeInTheDocument();
    expect(inputs.getByText("engineering-standards.md")).toBeInTheDocument();
    // One item is stale and the body supplies its sentence; the other two are not stale and supply none.
    expect(inputs.getAllByText("Stale")).toHaveLength(1);
    // The producer uses one sentence for the section and for every stale item, so it must reach the screen once.
    expect(timesShown(DECLARED_STALE_NOTE)).toBe(1);
    expect(screen.queryByText(NO_INPUTS)).not.toBeInTheDocument();

    const observed = within(screen.getByRole("region", { name: "Observed" }));
    expect(observed.getByText(OBSERVED_NOTE)).toBeInTheDocument();
    expect(observed.getByText(/0 findings across 1 scope/)).toBeInTheDocument();
  });

  it("says it zero times on a report-4 body that declared nothing, and shows the no-inputs state instead", async () => {
    setup(REPORT_WITH_NOTHING_DECLARED);
    await screen.findByRole("heading", { name: "Review results" });

    expect(timesShown(PREDATES_SECTIONS_SENTENCE)).toBe(0);
    const declared = within(screen.getByRole("region", { name: "Declared" }));
    expect(declared.getByText(NO_INPUTS)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Declared for this review" })).not.toBeInTheDocument();
  });

  it("keeps the predates state and the no-inputs state mutually exclusive", async () => {
    setup(REPORT_PREDATES_SECTIONS);
    await screen.findByRole("heading", { name: "Review results" });
    expect(timesShown(PREDATES_SECTIONS_SENTENCE)).toBe(1);
    expect(timesShown(NO_INPUTS)).toBe(0);
  });

  // The four combinations below exist because the contract makes the two sections independently optional. A reader that
  // returned as soon as `declared` was missing would drop an `observed` the body did send, and that is a defect rather
  // than a missing test.

  it("renders Declared and no Observed when only declared is present", async () => {
    setup({ ...REPORT_THREE_BODY, schema_version: "report-4", declared: REPORT_WITH_DECLARED_ITEMS.declared });
    await screen.findByRole("heading", { name: "Review results" });

    expect(screen.getByRole("region", { name: "Declared" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Observed" })).not.toBeInTheDocument();
  });

  it("renders Observed and no Declared when only observed is present, and invents no sentence for the missing one", async () => {
    // No limitations sentence either, because the server did not send one: this body simply has no declared section.
    setup({ ...REPORT_THREE_BODY, schema_version: "report-4", observed: REPORT_WITH_DECLARED_ITEMS.observed });
    await screen.findByRole("heading", { name: "Review results" });

    const observed = within(screen.getByRole("region", { name: "Observed" }));
    expect(observed.getByText(OBSERVED_NOTE)).toBeInTheDocument();
    expect(observed.getByText(/0 findings across 1 scope/)).toBeInTheDocument();

    // The missing section says nothing at all: no heading, no empty state, and above all no sentence we composed to
    // stand in for copy the server owns and did not send.
    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    expect(screen.queryByText(NO_INPUTS)).not.toBeInTheDocument();
    expect(timesShown(PREDATES_SECTIONS_SENTENCE)).toBe(0);
    expect(timesShown(UNREADABLE)).toBe(0);
  });

  it("renders neither section when neither is present", async () => {
    setup({ ...REPORT_THREE_BODY, schema_version: "report-4" });
    await screen.findByRole("heading", { name: "Review results" });

    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Observed" })).not.toBeInTheDocument();
    expect(timesShown(NO_INPUTS)).toBe(0);
    expect(timesShown(UNREADABLE)).toBe(0);
  });

  it("renders both sections when both are present", async () => {
    setup(REPORT_WITH_DECLARED_ITEMS);
    await screen.findByRole("heading", { name: "Review results" });

    expect(screen.getByRole("region", { name: "Declared" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Observed" })).toBeInTheDocument();
  });

  it("renders the unreadable sentence and still renders Observed when declared is not the contract's shape", async () => {
    // Present, not null, and not an object: the one state no server path produces and no body can describe.
    setup({ ...REPORT_THREE_BODY, schema_version: "report-4", declared: "not a section", observed: REPORT_WITH_DECLARED_ITEMS.observed });
    await screen.findByRole("heading", { name: "Review results" });

    expect(timesShown(UNREADABLE)).toBe(1);
    expect(timesShown(PREDATES_SECTIONS_SENTENCE)).toBe(0);
    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    // The other section is not collateral damage: it is read on its own evidence.
    expect(screen.getByRole("region", { name: "Observed" })).toBeInTheDocument();
  });

  it("keeps the identifiers and digests it is given in provenance rather than in prose", async () => {
    setup(REPORT_WITH_DECLARED_ITEMS);
    await screen.findByRole("heading", { name: "Review results" });

    for (const identifier of [
      "e7f8a9b0-5555-4e6f-8a71-0000000000b1",
      "5f2c9d61-0a7b-4c3e-9a11-6d1f2b7c8e01",
    ]) {
      expect(screen.getByText(new RegExp(identifier)).closest("details")).not.toBeNull();
    }
    // A digest and an environment are provenance too, and neither reaches the page face.
    expect(screen.getByText(`sha256 ${"c".repeat(64)}`).closest("details")).not.toBeNull();
    expect(screen.getByText("environment staging").closest("details")).not.toBeNull();
  });

  it("treats a null declared section as absent, which the contract allows and the producer never emits", async () => {
    setup({ ...REPORT_THREE_BODY, schema_version: "report-4", declared: null, observed: null });
    await screen.findByRole("heading", { name: "Review results" });

    // Absent means this component says nothing at all, and adds no sentence of its own in either direction.
    expect(screen.queryByRole("region", { name: "Declared" })).not.toBeInTheDocument();
    expect(timesShown(NO_INPUTS)).toBe(0);
    expect(timesShown(UNREADABLE)).toBe(0);
  });
});
