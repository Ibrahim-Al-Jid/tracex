import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { CoverageRecord } from "../reports/api";
import { CoverageChecksTable } from "./CoverageChecksTable";

const record = (checkId: string, state: CoverageRecord["state"]): CoverageRecord => ({
  check_id: checkId,
  state,
  eligible_count: 1,
  reviewed_count: state === "executed" ? 1 : 0,
  reason: state === "executed" ? null : `because ${state}`,
} as CoverageRecord);

const records = [
  record("CAP-A", "executed"),
  record("CAP-B", "skipped"),
  record("CAP-C", "skipped"),
  record("CAP-D", "failed"),
];

// The region is named by the heading the page owns, so the test renders that heading with the id it names.
const table = () => screen.getByRole("region");
const renderTable = (rows: CoverageRecord[], reasonHeading: "Why" | "Reason" = "Why", unsupportedTone: "neutral" | "warn" = "neutral") =>
  render(<><h2 id="coverage">Coverage</h2><CoverageChecksTable records={rows} headingId="coverage" reasonHeading={reasonHeading} unsupportedTone={unsupportedTone} /></>);

describe("the coverage checks table", () => {
  it("shows every check until the reader narrows it", () => {
    renderTable(records);
    expect(within(table()).getAllByRole("row")).toHaveLength(records.length + 1);
    expect(screen.getByText("All 4 checks")).toBeInTheDocument();
  });

  it("narrows to the state a reader picks and says how many are left", async () => {
    const user = userEvent.setup();
    renderTable(records);
    await user.selectOptions(screen.getByLabelText("Check state"), "skipped");
    expect(within(table()).getAllByRole("row")).toHaveLength(3);
    expect(screen.getByText("2 of 4 checks")).toBeInTheDocument();
  });

  it("says so when nothing in the review is in that state", async () => {
    const user = userEvent.setup();
    renderTable([record("CAP-A", "executed")], "Reason", "warn");
    await user.selectOptions(screen.getByLabelText("Check state"), "executed");
    expect(screen.getByText("All 1 checks")).toBeInTheDocument();
    expect(within(table()).getAllByRole("row")).toHaveLength(2);
  });

  it("offers only the states this review actually holds", () => {
    renderTable([record("CAP-A", "executed")]);
    const options = within(screen.getByLabelText("Check state")).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["Every check (1)", "Executed (1)"]);
  });
});
