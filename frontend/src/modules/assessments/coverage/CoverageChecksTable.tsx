import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { checkLabel } from "../findings/rule-names";
import type { CoverageRecord } from "../reports/api";

const stateTone: Record<string, BadgeTone> = {
  executed: "ok", skipped: "warn", failed: "danger", not_applicable: "neutral", budget_limited: "warn",
};

export function CoverageChecksTable({ records, headingId, reasonHeading, unsupportedTone }: {
  records: readonly CoverageRecord[];
  headingId: string;
  reasonHeading: "Why" | "Reason";
  unsupportedTone: "neutral" | "warn";
}) {
  return (
    <div role="region" aria-labelledby={headingId} tabIndex={0} className="tx-panel mt-2 overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent">
      <table className="tx-data-table w-full text-left text-xs">
        <caption className="sr-only">Every registered check and whether it ran</caption>
        <thead className="border-b border-border text-fg-subtle">
          <tr>
            <th scope="col" className="px-3 py-2 font-medium">Check</th>
            <th scope="col" className="px-3 py-2 font-medium">State</th>
            <th scope="col" className="px-3 py-2 font-medium">Eligible</th>
            <th scope="col" className="px-3 py-2 font-medium">Reviewed</th>
            <th scope="col" className="px-3 py-2 font-medium">{reasonHeading}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {records.map((c) => (
            <tr key={c.check_id}>
              <td className="px-3 py-2 text-fg">
                {/* The check's name, with its id beside it as the expert's handle on the same row. */}
                {checkLabel(c.check_id)}
                <span className="ml-2 font-mono text-xs text-fg-subtle">{c.check_id}</span>
              </td>
              <td className="px-3 py-2"><Badge tone={c.state === "unsupported" ? unsupportedTone : (stateTone[c.state] ?? "neutral")}>{c.state}</Badge></td>
              <td className="px-3 py-2 text-fg-muted">{c.eligible_count}</td>
              <td className="px-3 py-2 text-fg-muted">{c.reviewed_count}</td>
              <td className="px-3 py-2 text-fg-subtle">{c.reason ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
