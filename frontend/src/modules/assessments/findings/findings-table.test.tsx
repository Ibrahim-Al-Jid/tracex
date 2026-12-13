import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReportFinding } from "../reports/api";
import { FindingsTable } from "./FindingsTable";

const row = (findingId: string): ReportFinding => ({
  finding_id: findingId, occurrence_id: `occ-${findingId}`, fingerprint: `fp-${findingId}`, weakness_id: "WK-001",
  severity: "high", lifecycle: "open", priority: "P2", confidence: "high", needs_review: false,
  merged_observations: 1, evidence_digest: "digest", evidence: [], locator: { path: "src/a.py", start_line: 4, end_line: 6 },
} as unknown as ReportFinding);

const bodyRows = () => screen.getAllByRole("row").slice(1); // the header is the first row

describe("the findings table says which row the pane is showing (TX-094)", () => {
  it("marks the picked row as current, and no row claims to be selected", () => {
    // `aria-selected` on a `<tr>` in a plain table is not a state a screen reader reads: selection belongs to a row in
    // a grid or a listbox, and this is a table. The state the row actually carries is "the pane is showing this one".
    render(<FindingsTable rows={[row("f1"), row("f2")]} selectedId="f2" pick={() => undefined} />);
    const [, second] = bodyRows();
    expect(second).toHaveAttribute("aria-current", "true");
    expect(bodyRows()[0]).not.toHaveAttribute("aria-current");
    for (const tr of bodyRows()) expect(tr).not.toHaveAttribute("aria-selected");
  });

  it("still picks a row by mouse and by the Finding cell's button, which is the keyboard path", async () => {
    const picked: string[] = [];
    render(<FindingsTable rows={[row("f1"), row("f2")]} selectedId="f1" pick={(id) => picked.push(id)} />);
    await userEvent.click(bodyRows()[1] as HTMLElement);
    await userEvent.click(screen.getAllByRole("button")[0] as HTMLElement);
    expect(picked).toEqual(["f2", "f1"]);
  });
});
