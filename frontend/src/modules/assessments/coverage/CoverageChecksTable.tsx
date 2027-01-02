import { useMemo, useState } from "react";
import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { Select } from "../../../shared/ui/forms/select";
import { checkLabel } from "../findings/rule-names";
import type { CoverageRecord } from "../reports/api";

const stateTone: Record<string, BadgeTone> = {
  executed: "ok", skipped: "warn", failed: "danger", not_applicable: "neutral", budget_limited: "warn",
};

/** The states in the order a reader looks for them: what ran, what did not, and what could not run at all. */
const STATE_ORDER = ["executed", "skipped", "failed", "budget_limited", "not_applicable", "unsupported"];

export function CoverageChecksTable({ records, headingId, reasonHeading, unsupportedTone }: {
  records: readonly CoverageRecord[];
  headingId: string;
  reasonHeading: "Why" | "Reason";
  unsupportedTone: "neutral" | "warn";
}) {
  // The one question a reader has of this table is "what did not run", and with a full registry that meant reading
  // thirty-odd rows. The filter is local because the report already holds every row.
  const [state, setState] = useState("");
  const states = useMemo(() => STATE_ORDER.filter((value) => records.some((record) => record.state === value)), [records]);
  const shown = state === "" ? records : records.filter((record) => record.state === state);
  return (
    <div className="mt-2">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <label htmlFor={`${headingId}-state`} className="mb-1 block text-xs text-fg-muted">Check state</label>
          <Select id={`${headingId}-state`} value={state} onChange={(event) => setState(event.target.value)} className="w-56">
            <option value="">Every check ({records.length})</option>
            {states.map((value) => (
              <option key={value} value={value}>
                {value === "executed" ? "Executed" : value.replace(/_/g, " ")} ({records.filter((record) => record.state === value).length})
              </option>
            ))}
          </Select>
        </div>
        <p className="text-xs text-fg-muted">
          {shown.length === records.length ? `All ${records.length} checks` : `${shown.length} of ${records.length} checks`}
        </p>
      </div>
      {shown.length === 0 && <p className="tx-panel mt-2 p-4 text-sm text-fg-muted">No check in this review is in that state.</p>}
      {shown.length > 0 && (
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
          {shown.map((c) => (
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
      )}
    </div>
  );
}
