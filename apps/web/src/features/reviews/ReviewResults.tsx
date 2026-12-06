// What a finished review found and what it covered, from the stored report and nothing recomputed. The results live in
// one place, the review workspace, so a reader is never asked to choose between a report and a findings list.
import { AlertTriangle, FileCode2, ShieldAlert } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import type { CoverageRecord, ReportFinding, TracexReport } from "../../api/client";
import { Badge, type BadgeTone } from "../../components/ui/badge";
import { Label } from "../../components/ui/label";
import { coverageSentence, findingsSentence, noFindingsOutcome } from "./coverage-summary";
import { checkLabel } from "./rule-names";
import { FindingTitle } from "./FindingTitle";
import { locatorText } from "./locator";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};

const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };

const coverageTone: Record<string, BadgeTone> = {
  executed: "ok", skipped: "warn", not_applicable: "neutral", unsupported: "warn", failed: "danger", budget_limited: "warn",
};

function EvidenceCard({ finding, projectId, scanId }: { finding: ReportFinding; projectId: string; scanId: string }) {
  return (
    <li className="rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2">
            <Badge tone={severityTone[finding.severity] ?? "neutral"}>{finding.severity}</Badge>
            {/* The issue itself is the way in to its own screen, on this review. */}
            <Link
              to={`/projects/${projectId}/findings/${finding.finding_id}?review=${encodeURIComponent(scanId)}`}
              className="inline-flex min-h-6 items-center text-sm font-medium text-accent underline hover:opacity-80"
            >
              <FindingTitle weaknessId={finding.weakness_id} />
            </Link>
            {finding.needs_review && <Badge tone="warn">Needs review</Badge>}
            <Badge tone={priorityTone[finding.priority] ?? "neutral"}>{finding.priority}</Badge>
          </p>
          <p className="mt-2 flex items-center gap-2 font-mono text-xs text-fg-muted">
            <FileCode2 size={13} aria-hidden="true" className="shrink-0 text-fg-subtle" />
            <span className="break-all">{locatorText(finding.locator)}</span>
          </p>
        </div>
        <span className="text-[0.6875rem] tracking-wide text-fg-subtle uppercase">{finding.lifecycle}</span>
      </div>

      {finding.suggested_resolution && (
        <div className="mt-3 rounded-md border border-border bg-canvas/40 p-3">
          <p className="text-[0.6875rem] font-medium tracking-wide text-fg-subtle uppercase">Suggested resolution</p>
          <p className="mt-1 text-xs text-fg-muted">{finding.suggested_resolution}</p>
        </div>
      )}

      {finding.evidence.length > 0 && (
        <ul className="mt-3 space-y-1">
          {finding.evidence.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-2 text-[0.6875rem] text-fg-subtle">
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
          stays one action away rather than on the card a reader is scanning. */}
      <details className="mt-3 text-[0.6875rem] text-fg-subtle">
        <summary className="inline-flex min-h-6 cursor-pointer items-center text-fg-muted">Technical provenance</summary>
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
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
          <div className="flex gap-2 sm:col-span-2">
            <dt>Evidence digest</dt>
            <dd className="font-mono break-all">{finding.evidence_digest}</dd>
          </div>
          {finding.evidence.map((e) => (
            <div key={e.id} className="flex gap-2 sm:col-span-2">
              <dt>Evidence {e.id}</dt>
              <dd className="font-mono break-all">{e.content_digest}</dd>
            </div>
          ))}
        </dl>
      </details>
    </li>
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
  const setFilter = (next: Filter) => {
    const search = new URLSearchParams(params);
    if (next === "all") search.delete("show");
    else search.set("show", next);
    setParams(search, { replace: true });
  };
  const needsReview = findings.filter((f) => f.needs_review).length;
  const rows = filter === "all" ? findings : findings.filter((f) => f.validation_state === filter);
  // The empty state needs the run's coverage, which the section is handed by the results it sits in.
  const outcome = noFindingsOutcome(partial, records);

  return (
    <>
      <div className="mt-8 flex flex-wrap items-center justify-between gap-2">
        <h2 id="findings-h" className="text-sm font-semibold">Findings</h2>
        {findings.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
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
        )}
      </div>

      {findings.length === 0 ? (
        <p
          role={outcome.clear ? undefined : "status"}
          className={`mt-2 flex items-center gap-2 rounded-lg border p-4 text-sm ${outcome.clear ? "border-border bg-surface text-fg-muted" : "border-warn/40 bg-warn-soft text-warn"}`}
        >
          <ShieldAlert size={15} aria-hidden="true" className={outcome.clear ? "text-ok" : "text-warn"} /> {outcome.text}
        </p>
      ) : (
        <>
          <p className="mt-1 text-xs text-fg-subtle">
            {rows.length === findings.length
              ? `${findings.length} of ${findings.length} shown`
              : `${rows.length} of ${findings.length} shown`}
            {needsReview > 0 && ` · ${needsReview} need${needsReview === 1 ? "s" : ""} review`}
          </p>
          {rows.length === 0 ? (
            <p className="mt-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
              No finding in this review is in that state. Choose All findings to see them all.
            </p>
          ) : (
            <ul aria-labelledby="findings-h" className="mt-2 space-y-3">
              {rows.map((f) => <EvidenceCard key={f.finding_id} finding={f} projectId={projectId} scanId={scanId} />)}
            </ul>
          )}
        </>
      )}
    </>
  );
}

export function ReviewResults({ projectId, scanId, report }: { projectId: string; scanId: string; report: TracexReport }) {
  const needsReview = report.findings.filter((f) => f.needs_review).length;

  return (
    <>
      {report.partial && (
        <div className="mt-4 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
          <AlertTriangle size={15} aria-hidden="true" className="mt-0.5 shrink-0" />
          <p>This run is partial: at least one registered check did not run. The limitations in the summary say which.</p>
        </div>
      )}

      {/* One summary a reader can act on: how many findings, how many still need a person, what actually ran, and what
          the run could not cover. It stays beside the results instead of being a section further down the page. */}
      <div className="mt-5 rounded-lg border border-border bg-surface p-4">
        <p className="text-sm font-medium">{findingsSentence(report.findings.length, needsReview)}</p>
        <p className="mt-1 text-xs text-fg-muted">{coverageSentence(report.coverage.records)}</p>
        {report.limitations.length > 0 && (
          <ul aria-label="Limitations of this review" className="mt-2 list-disc space-y-1 pl-5 text-xs text-fg-muted">
            {report.limitations.map((l) => <li key={l}>{l}</li>)}
          </ul>
        )}
      </div>

      <FindingsSection findings={report.findings} partial={report.partial} records={report.coverage.records} projectId={projectId} scanId={scanId} />

      <h2 id="coverage-h" className="mt-8 text-sm font-semibold">Coverage</h2>
      <div role="region" aria-labelledby="coverage-h" tabIndex={0} className="mt-2 overflow-x-auto rounded-lg border border-border bg-surface focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent">
        <table className="w-full text-left text-xs">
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
                  <span className="ml-2 font-mono text-[0.6875rem] text-fg-subtle">{c.check_id}</span>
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
                <span className="font-mono text-[0.6875rem] text-fg-subtle">{n.check_id}</span>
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

      <p className="mt-6 text-xs">
        {/* The full evidence list stays reachable, as the expert tool it is, and it stays on this review. */}
        <Link to={`/projects/${projectId}/evidence?review=${encodeURIComponent(scanId)}`} className="inline-flex min-h-6 items-center text-fg-muted underline hover:text-fg">
          Browse all evidence of this review
        </Link>
      </p>
    </>
  );
}
