import { Badge } from "../../../shared/ui/data-display/badge";
import { locatorText } from "../evidence/locator";
import type { ReportFinding } from "../reports/api";
import { PriorityBadge, SeverityBadge } from "./FindingBadges";
import { FindingTitle } from "./FindingTitle";

export function FindingsTable({ rows, selectedId, pick }: {
  rows: readonly ReportFinding[];
  selectedId: string;
  pick: (findingId: string) => void;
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
          </tr>
        </thead>
        <tbody>
          {rows.map((f) => {
            const isPicked = selectedId === f.finding_id;
            return (
              <tr
                key={f.finding_id}
                aria-selected={isPicked}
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
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
