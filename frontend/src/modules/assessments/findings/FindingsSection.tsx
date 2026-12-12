import { useEffect } from "react";
import { ShieldAlert } from "lucide-react";
import { useSearchParams } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { noFindingsOutcome } from "../coverage/coverage-summary";
import { locatorText } from "../evidence/locator";
import type { CoverageRecord, ReportFinding } from "../reports/api";
import { FindingPreview } from "./FindingPreview";
import { FINDING_FILTERS, FindingsFilters } from "./FindingsFilters";
import { FindingsTable, type DecisionColumn } from "./FindingsTable";
import { useDecisions } from "./hooks";

/**
 * The findings of the review being read, in the review workspace. The filter starts at "All findings": a reader who
 * never touches it still sees every finding, including the ones nobody has assessed yet, and the line above the list
 * always says how many there are and how many still need a person.
 */
export function FindingsSection({ findings, partial, records, projectId, scanId }: { findings: readonly ReportFinding[]; partial: boolean; records: readonly CoverageRecord[]; projectId: string; scanId: string }) {
  // The choice is in the address, so reloading the page or handing the link on keeps the reader where they were.
  const [params, setParams] = useSearchParams();
  const chosen = params.get("show");
  const filter = FINDING_FILTERS.find((f) => f.value === chosen)?.value ?? "all";
  // Every narrowing lives in the address under its own name, so a link can carry the three of them and a reload lands on
  // the same rows.
  const severity = params.get("severity") ?? "";
  const check = params.get("check") ?? "";
  const file = params.get("file") ?? "";
  const setParam = (key: string, next: string) => {
    const search = new URLSearchParams(params);
    if (next === "") search.delete(key);
    else search.set(key, next);
    setParams(search, { replace: true });
  };
  const resetFilters = () => {
    // The picked row goes with the filters: a row picked under a filter that is being cleared would otherwise stay in the
    // address and hold the pane on a finding the reader did not ask for.
    const search = new URLSearchParams(params);
    for (const key of ["show", "severity", "check", "file", "finding"]) search.delete(key);
    setParams(search, { replace: true });
  };
  // The choices offered are the ones this review actually has, so a filter cannot be set to something with no rows.
  const severities = [...new Set(findings.map((f) => f.severity))].sort();
  const checks = [...new Set(findings.map((f) => f.weakness_id))].sort();
  const rows = findings.filter((f) =>
    (filter === "all" || f.validation_state === filter)
    && (severity === "" || f.severity === severity)
    && (check === "" || f.weakness_id === check)
    && (file === "" || locatorText(f.locator).toLowerCase().includes(file.toLowerCase())));
  const narrowed = rows.length !== findings.length;
  // The row a reader picked lives in the address like the filters beside it, so a link that carries the filters also
  // lands on the row that was picked under them. Until one is picked, the first row of the current filters stands in, so
  // the pane is never empty while the review has findings.
  const picked = params.get("finding") ?? "";
  const selected = rows.find((f) => f.finding_id === picked) ?? rows[0] ?? null;
  const selectedId = selected?.finding_id ?? "";
  const pick = (findingId: string) => setParam("finding", findingId);
  // When a filter leaves the picked row out, the pane falls back to the first row of what is left. The address is then
  // corrected to that row, so it never names a finding the reader cannot see.
  useEffect(() => {
    if (picked === "" || selectedId === "" || selectedId === picked) return;
    setParams((prev) => {
      const search = new URLSearchParams(prev);
      search.set("finding", selectedId);
      return search;
    }, { replace: true });
  }, [picked, selectedId, setParams]);
  // The empty state needs the run's coverage, which the section is handed by the results it sits in.
  const outcome = noFindingsOutcome(partial, records);
  // The decisions are a person's and were taken after this report was stored, so they are read from the findings route
  // and printed beside the stored assessment rather than being expected inside it.
  const decisions = useDecisions(projectId, scanId);
  // Three states, because two of them are not "nobody has decided": a read in flight and a read that failed say so.
  // A refresh in flight is not current: cached rows are not shown as today's answer while a newer one is on its way.
  const decisionColumn: DecisionColumn = decisions.isError
    ? { state: "unavailable" }
    : decisions.isSuccess && !decisions.isFetching
      ? { state: "ready", map: decisions.data }
      : { state: "loading" };

  return (
    <>
      <div className="mt-8 flex flex-wrap items-center justify-between gap-2">
        <h2 id="findings-h" className="text-base font-semibold">Findings</h2>
        {findings.length > 0 && (
          <FindingsFilters filter={filter} severity={severity} check={check} file={file} severities={severities}
            checks={checks} narrowed={narrowed} setParam={setParam} resetFilters={resetFilters} />
        )}
      </div>

      {findings.length === 0 ? (
        <p
          role={outcome.clear ? undefined : "status"}
          className={`mt-2 flex items-center gap-2 rounded-lg border p-4 text-sm ${outcome.clear ? "border-border bg-surface text-fg-muted" : "border-warn/40 bg-warn-soft text-warn"}`}
        >
          <ShieldAlert size={16} aria-hidden="true" className={outcome.clear ? "text-ok" : "text-warn"} /> {outcome.text}
        </p>
      ) : (
        <>
          {/* The count is stated once, in the summary above; this line adds only what a filter changed. */}
          {narrowed && (
            <p role="status" className="mt-1 text-xs text-fg-subtle">
              {rows.length} of {findings.length} shown
            </p>
          )}
          {rows.length === 0 ? (
            <EmptyState
              icon={<ShieldAlert size={20} />}
              title="No finding matches these filters"
              line="No finding in this review matches the state, severity, check and file chosen above."
              action={
                <Button variant="outline" size="sm" onClick={resetFilters}>Show every finding</Button>
              }
            />
          ) : (
            <div className="mt-2 grid grid-cols-1 gap-4 min-[1200px]:grid-cols-[minmax(0,1fr)_22rem]">
              <FindingsTable rows={rows} selectedId={selectedId} pick={pick} decisions={decisionColumn} />
              {/* The detail of the row being read, beside the rows from 1200px where there is room for both. Below that
                  the rows are the whole page and the pane is one click away on the finding's own screen. */}
              <aside aria-label="Finding detail" className="hidden min-[1200px]:block">
                {selected !== null && <FindingPreview finding={selected} projectId={projectId} scanId={scanId} />}
              </aside>
            </div>
          )}
        </>
      )}
    </>
  );
}
