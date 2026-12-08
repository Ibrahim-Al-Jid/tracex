// What a finished review found and what it covered, from the stored report and nothing recomputed. The results live in
// one place, the review workspace, so a reader is never asked to choose between a report and a findings list.
import { useEffect } from "react";
import { AlertTriangle, ArrowUpRight, FileCode2, ScrollText, ShieldAlert } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import type { CoverageRecord, ReportFinding, TracexReport } from "../../../shared/api/client";
import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { Label } from "../../../shared/ui/forms/label";
import { noFindingsOutcome } from "../coverage/coverage-summary";
import { checkLabel } from "../findings/rule-names";
import { FindingTitle } from "../findings/FindingTitle";
import { locatorText } from "../evidence/locator";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};

const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };

const coverageTone: Record<string, BadgeTone> = {
  executed: "ok", skipped: "warn", not_applicable: "neutral", unsupported: "warn", failed: "danger", budget_limited: "warn",
};

function FindingDetail({ finding, projectId, scanId }: { finding: ReportFinding; projectId: string; scanId: string }) {
  return (
    <div className="tx-panel p-4">
      <p className="flex flex-wrap items-center gap-2">
        <Badge tone={severityTone[finding.severity] ?? "neutral"}>{finding.severity}</Badge>
        <Badge tone={priorityTone[finding.priority] ?? "neutral"}>{finding.priority}</Badge>
        {finding.needs_review && <Badge tone="warn">Needs review</Badge>}
      </p>
      <p className="mt-2 text-sm font-medium">
        {/* The issue itself is the way in to its own screen, on this review. */}
        <Link
          to={`/projects/${projectId}/findings/${finding.finding_id}?review=${encodeURIComponent(scanId)}`}
          className="inline-flex min-h-6 items-center text-accent underline hover:opacity-80"
        >
          <FindingTitle weaknessId={finding.weakness_id} />
        </Link>
      </p>
      <p className="mt-2 flex items-center gap-2 font-mono text-xs text-fg-muted">
        <FileCode2 size={14} aria-hidden="true" className="shrink-0 text-fg-subtle" />
        <span className="break-all">{locatorText(finding.locator)}</span>
      </p>
      <p className="mt-1 text-xs tracking-wide text-fg-subtle uppercase">{finding.lifecycle}</p>

      {finding.suggested_resolution && (
        <div className="mt-3 rounded-lg bg-surface-raised p-3">
          <p className="text-xs font-medium tracking-wide text-fg-subtle uppercase">Suggested resolution</p>
          <p className="mt-1 text-xs text-fg-muted">{finding.suggested_resolution}</p>
        </div>
      )}

      {finding.evidence.length > 0 && (
        <ul className="mt-3 space-y-1">
          {finding.evidence.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
              <span className="font-mono">{e.source_kind}</span>
              <span className="min-w-0 break-all font-mono">{locatorText(e.locator)}</span>
              {/* The record itself, one action away, on this review. */}
              <Link
                to={`/projects/${projectId}/evidence?review=${encodeURIComponent(scanId)}&evidence=${encodeURIComponent(e.id)}`}
                className="ml-auto inline-flex min-h-6 items-center text-accent underline hover:opacity-80"
              >
                Open this evidence record
              </Link>
            </li>
          ))}
        </ul>
      )}

      {/* Technical provenance: the registry key, the band, the merge count, the digests and the record ids. All of it
          stays one action away rather than in the row a reader is scanning. */}
      <details className="mt-3 text-xs text-fg-subtle">
        <summary className="inline-flex min-h-6 cursor-pointer items-center text-fg-muted">Technical provenance</summary>
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1">
          <div className="flex gap-2">
            <dt>Check</dt>
            <dd className="font-mono">{finding.weakness_id}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Confidence</dt>
            <dd>{finding.confidence}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Merged</dt>
            <dd>{finding.merged_observations} observation{finding.merged_observations === 1 ? "" : "s"}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Finding</dt>
            <dd className="font-mono break-all">{finding.finding_id}</dd>
          </div>
          <div className="flex gap-2">
            <dt>Evidence digest</dt>
            <dd className="font-mono break-all">{finding.evidence_digest}</dd>
          </div>
          {finding.evidence.map((e) => (
            <div key={e.id} className="flex gap-2">
              <dt>Evidence {e.id}</dt>
              <dd className="font-mono break-all">{e.content_digest}</dd>
            </div>
          ))}
        </dl>
      </details>
    </div>
  );
}

/** The states a reader can filter by, as the API declares them. "All findings" is the default, so nothing is hidden. */
const FILTERS = [
  { value: "all", label: "All findings" },
  { value: "needs_review", label: "Needs review" },
  { value: "validated", label: "Validated" },
  { value: "rejected", label: "Rejected" },
] as const;
type Filter = (typeof FILTERS)[number]["value"];

/**
 * The findings of the review being read, in the review workspace. The filter starts at "All findings": a reader who
 * never touches it still sees every finding, including the ones nobody has assessed yet, and the line above the list
 * always says how many there are and how many still need a person.
 */
export function FindingsSection({ findings, partial, records, projectId, scanId }: { findings: readonly ReportFinding[]; partial: boolean; records: readonly CoverageRecord[]; projectId: string; scanId: string }) {
  // The choice is in the address, so reloading the page or handing the link on keeps the reader where they were.
  const [params, setParams] = useSearchParams();
  const chosen = params.get("show");
  const filter: Filter = FILTERS.some((f) => f.value === chosen) ? (chosen as Filter) : "all";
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
  const setFilter = (next: Filter) => setParam("show", next === "all" ? "" : next);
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

  return (
    <>
      <div className="mt-8 flex flex-wrap items-center justify-between gap-2">
        <h2 id="findings-h" className="text-base font-semibold">Findings</h2>
        {findings.length > 0 && (
          <div className="flex flex-wrap items-end gap-2">
            <div>
              <Label htmlFor="findings-filter" className="mb-0">Show</Label>
              <select
                id="findings-filter"
                value={filter}
                onChange={(e) => setFilter(e.target.value as Filter)}
                className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
              >
                {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
              </select>
            </div>
            <div>
              <Label htmlFor="findings-severity" className="mb-0">Severity</Label>
              <select
                id="findings-severity"
                value={severity}
                onChange={(e) => setParam("severity", e.target.value)}
                className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
              >
                <option value="">Any severity</option>
                {severities.map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
            </div>
            <div>
              <Label htmlFor="findings-check" className="mb-0">Check</Label>
              <select
                id="findings-check"
                value={check}
                onChange={(e) => setParam("check", e.target.value)}
                className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
              >
                <option value="">Any check</option>
                {checks.map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
            </div>
            <div>
              <Label htmlFor="findings-file" className="mb-0">File</Label>
              <input
                id="findings-file"
                type="search"
                value={file}
                onChange={(e) => setParam("file", e.target.value)}
                placeholder="path"
                className="h-8 w-36 rounded-md border border-border-control bg-surface px-2 font-mono text-xs text-fg"
              />
            </div>
            {narrowed && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex h-8 items-center rounded-md px-2 text-xs text-fg-muted underline hover:text-fg"
              >
                Reset filters
              </button>
            )}
          </div>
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
                      const isPicked = selected?.finding_id === f.finding_id;
                      return (
                        <tr
                          key={f.finding_id}
                          aria-selected={isPicked}
                          className={`cursor-pointer border-t border-border ${isPicked ? "bg-surface-2" : "hover:bg-surface-2"}`}
                          onClick={() => pick(f.finding_id)}
                        >
                          <td className="px-3 py-2"><Badge tone={severityTone[f.severity] ?? "neutral"}>{f.severity}</Badge></td>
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
                          <td className="px-3 py-2"><Badge tone={priorityTone[f.priority] ?? "neutral"}>{f.priority}</Badge></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {/* The detail of the row being read, beside the rows from 1200px where there is room for both. Below that
                  the rows are the whole page and the pane is one click away on the finding's own screen. */}
              <aside aria-label="Finding detail" className="hidden min-[1200px]:block">
                {selected !== null && <FindingDetail finding={selected} projectId={projectId} scanId={scanId} />}
              </aside>
            </div>
          )}
        </>
      )}
    </>
  );
}

export function ReviewResults({ projectId, scanId, report }: { projectId: string; scanId: string; report: TracexReport }) {
  const needsReview = report.findings.filter((f) => f.needs_review).length;
  const executed = report.coverage.records.filter((r) => r.state === "executed").length;
  const skipped = report.coverage.records.filter((r) => r.state === "skipped").length;
  const reviewQuery = `?review=${encodeURIComponent(scanId)}`;

  return (
    <>
      {report.partial && (
        <div className="mt-4 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
          <AlertTriangle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
          <p>This run is partial: at least one registered check did not run. The limitations in the summary say which.</p>
        </div>
      )}

      {/* One summary a reader can act on: how many findings, how many still need a person, what actually ran, and what
          the run could not cover. It stays beside the results instead of being a section further down the page. */}
      <section aria-labelledby="report-summary-h" className="tx-panel mt-5 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 basis-72">
            <h2 id="report-summary-h" className="flex items-center gap-2 text-base font-semibold">
              <ScrollText size={16} aria-hidden="true" className="text-accent" /> Report summary
            </h2>
            {/* One strip for the four numbers a reader acts on. The sentences and the per-severity badges said the same
                things again in words, so the numbers say them once. */}
            <dl aria-label="This review in numbers" className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {([
                ["Findings", report.findings.length],
                ["Need review", needsReview],
                ["Checks run", executed],
                ["Checks skipped", skipped],
              ] as const).map(([label, value]) => (
                <div key={label} className="rounded-lg bg-surface-raised px-3 py-2">
                  <dt className="text-xs text-fg-subtle">{label}</dt>
                  <dd className="text-lg font-semibold text-fg">{value}</dd>
                </div>
              ))}
            </dl>
            {report.limitations.length > 0 && (
              <ul aria-label="Limitations of this review" className="mt-2 list-disc space-y-1 pl-5 text-xs text-fg-muted">
                {report.limitations.map((l) => <li key={l}>{l}</li>)}
              </ul>
            )}
          </div>
          <div className="flex flex-col items-start gap-1 text-sm">
            <Link to={`/projects/${projectId}/evidence${reviewQuery}`} className="inline-flex min-h-8 items-center gap-1 text-accent hover:underline">
              Browse all evidence of this review <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
            <Link to={`/projects/${projectId}/coverage${reviewQuery}`} className="inline-flex min-h-8 items-center gap-1 text-accent hover:underline">
              Coverage and files for this review <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          </div>
        </div>
      </section>

      <FindingsSection findings={report.findings} partial={report.partial} records={report.coverage.records} projectId={projectId} scanId={scanId} />

      <h2 id="coverage-h" className="mt-8 text-base font-semibold">Coverage</h2>
      <div role="region" aria-labelledby="coverage-h" tabIndex={0} className="tx-panel mt-2 overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent">
        <table className="tx-data-table w-full text-left text-xs">
          <caption className="sr-only">Every registered check and whether it ran</caption>
          <thead className="border-b border-border text-fg-subtle">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">Check</th>
              <th scope="col" className="px-3 py-2 font-medium">State</th>
              <th scope="col" className="px-3 py-2 font-medium">Eligible</th>
              <th scope="col" className="px-3 py-2 font-medium">Reviewed</th>
              <th scope="col" className="px-3 py-2 font-medium">Reason</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {report.coverage.records.map((c) => (
              <tr key={c.check_id}>
                <td className="px-3 py-2 text-fg">
                  {/* The check's own name, with the id beside it as the expert's handle on the same row. */}
                  {checkLabel(c.check_id)}
                  <span className="ml-2 font-mono text-xs text-fg-subtle">{c.check_id}</span>
                </td>
                <td className="px-3 py-2"><Badge tone={coverageTone[c.state] ?? "neutral"}>{c.state}</Badge></td>
                <td className="px-3 py-2 text-fg-muted">{c.eligible_count}</td>
                <td className="px-3 py-2 text-fg-muted">{c.reviewed_count}</td>
                <td className="px-3 py-2 text-fg-subtle">{c.reason ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {report.not_applicable.length > 0 && (
        <>
          <h2 id="not-applicable-h" className="mt-8 text-sm font-semibold">Not applicable</h2>
          <p className="mt-1 text-xs text-fg-subtle">Checks that had nothing to look at in this snapshot. They are not failures.</p>
          <ul aria-labelledby="not-applicable-h" className="mt-2 space-y-1 text-xs text-fg-muted">
            {report.not_applicable.map((n) => (
              <li key={n.check_id}>
                <span className="text-fg">{checkLabel(n.check_id)}</span>: {n.reason ?? "no reason recorded"}{" "}
                <span className="font-mono text-xs text-fg-subtle">{n.check_id}</span>
              </li>
            ))}
          </ul>
        </>
      )}

      {report.exclusions.length > 0 && (
        <>
          <h2 id="exclusions-h" className="mt-8 text-sm font-semibold">Exclusions</h2>
          <p className="mt-1 text-xs text-fg-subtle">Paths the review did not read.</p>
          <ul aria-labelledby="exclusions-h" className="mt-2 space-y-1 text-xs text-fg-muted">
            {report.exclusions.map((e) => (
              <li key={`${e.path}:${e.reason}`}><span className="font-mono break-all text-fg">{e.path}</span>: <span className="font-mono">{e.reason}</span></li>
            ))}
          </ul>
        </>
      )}

      {report.model && (
        <>
          <h2 id="model-h" className="mt-8 text-sm font-semibold">Model use</h2>
          <p className="mt-2 text-xs text-fg-muted">
            {report.model.provider} ({report.model.models.join(", ") || "no model named"}): {report.model.calls} call{report.model.calls === 1 ? "" : "s"},{" "}
            {report.model.charged_tokens.toLocaleString()} tokens{report.model.stopped ? ", stopped at the budget" : ""}.
          </p>
        </>
      )}

    </>
  );
}
