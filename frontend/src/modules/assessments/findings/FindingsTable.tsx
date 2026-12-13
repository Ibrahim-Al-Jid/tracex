import { Badge } from "../../../shared/ui/data-display/badge";
import { locatorText } from "../evidence/locator";
import type { Disposition } from "./api";
import type { ReportFinding } from "../reports/api";
import { DispositionBadge, PriorityBadge, SeverityBadge } from "./FindingBadges";

/**
 * What the decisions read is doing, said out loud. A cell that printed "Open" while the read was still in flight, had
 * failed, or did not cover the row would be a claim the API never made: an accepted risk would show as open.
 */
export type DecisionColumn =
  | { state: "loading" }
  | { state: "unavailable" }
  | { state: "ready"; map: ReadonlyMap<string, Disposition | null> };
import { FindingTitle } from "./FindingTitle";

export function FindingsTable({ rows, selectedId, pick, decisions }: {
  rows: readonly ReportFinding[];
  selectedId: string;
  pick: (findingId: string) => void;
  /** The decision in force on each finding, read from the findings route: the report is the assessment as stored. */
  decisions?: DecisionColumn;
}) {
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-surface">
      <table aria-labelledby="findings-h" className="tx-data-table w-full text-left text-sm">
        <thead>
          <tr>
            <th scope="col">Severity</th>
            <th scope="col">Finding</th>
            <th scope="col">File and line</th>
            <th scope="col">State</th>
            <th scope="col">Priority</th>
            <th scope="col">Decision</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((f) => {
            const isPicked = selectedId === f.finding_id;
            return (
              <tr
                key={f.finding_id}
                // `aria-current`, not `aria-selected`: selection is a state of a row inside a grid or a listbox, and
                // this is a plain table, where a screen reader is right to ignore `aria-selected` entirely. "This is
                // the row the pane is showing" is what the state means, which is what `aria-current` says and what is
                // valid here. The click is a mouse shortcut: the keyboard path is the Finding cell's button below.
                aria-current={isPicked ? "true" : undefined}
                className={`cursor-pointer border-t border-border ${isPicked ? "bg-surface-2" : "hover:bg-surface-2"}`}
                onClick={() => pick(f.finding_id)}
              >
                <td className="px-3 py-2"><SeverityBadge value={f.severity} /></td>
                <td className="px-3 py-2">
                  {/* The title picks the row for the pane; the pane carries the way to the finding's own screen. */}
                  <button
                    type="button"
                    onClick={(event) => { event.stopPropagation(); pick(f.finding_id); }}
                    className="text-left font-medium text-fg hover:text-accent"
                  >
                    <FindingTitle weaknessId={f.weakness_id} />
                  </button>
                  {f.needs_review && <span className="ml-2 align-middle"><Badge tone="warn">Needs review</Badge></span>}
                </td>
                <td className="px-3 py-2 font-mono text-xs text-fg-muted">
                  <span className="break-all">{locatorText(f.locator)}</span>
                </td>
                <td className="px-3 py-2 text-xs tracking-wide text-fg-subtle uppercase">{f.lifecycle}</td>
                <td className="px-3 py-2"><PriorityBadge value={f.priority} /></td>
                <td className="px-3 py-2" data-testid={`decision-${f.finding_id}`}>
                  <DecisionCell column={decisions} findingId={f.finding_id} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** One cell of the decision column: a badge only when the API answered, and never a guess in the meantime. */
function DecisionCell({ column, findingId }: { column: DecisionColumn | undefined; findingId: string }) {
  if (column === undefined || column.state === "loading") {
    return <span className="text-xs text-fg-subtle">Checking…</span>;
  }
  if (column.state === "unavailable") {
    return <span className="text-xs text-fg-subtle">Not available</span>;
  }
  // A key that is present with null is a finding the answer covered and nobody has decided about: open. A key that is
  // absent is a finding the answer did not cover, and saying "open" for it would be a claim the API never made.
  if (!column.map.has(findingId)) {
    return <span className="text-xs text-fg-subtle">Not returned</span>;
  }
  const decision = column.map.get(findingId);
  return <DispositionBadge value={decision?.state ?? "open"} />;
}
