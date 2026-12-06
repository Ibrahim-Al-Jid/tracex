// What a finished review found and what it covered, from the stored report and nothing recomputed. The results live in
// one place, the review workspace, so a reader is never asked to choose between a report and a findings list.
import { AlertTriangle, FileCode2, ShieldAlert } from "lucide-react";
import { Link } from "react-router";
import type { ReportFinding, TracexReport } from "../../api/client";
import { Badge, type BadgeTone } from "../../components/ui/badge";
import { FindingTitle } from "./FindingTitle";
import { locatorText } from "./locator";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};

const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };

const coverageTone: Record<string, BadgeTone> = {
  executed: "ok", skipped: "warn", not_applicable: "neutral", unsupported: "warn", failed: "danger", budget_limited: "warn",
};

function EvidenceCard({ finding }: { finding: ReportFinding }) {
  return (
    <li className="rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2">
            <Badge tone={severityTone[finding.severity] ?? "neutral"}>{finding.severity}</Badge>
            <span className="text-sm font-medium"><FindingTitle weaknessId={finding.weakness_id} /></span>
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
              {/* One digest, one presentation: twelve characters and an ellipsis, the whole value on hover. */}
              <span className="font-mono" title={e.content_digest}>{e.content_digest.slice(0, 12)}…</span>
            </li>
          ))}
        </ul>
      )}

      {/* Provenance in secondary text: the registry key, the band, the merge count and the digest, none of them lost. */}
      <p className="mt-2 flex flex-wrap items-center gap-2 text-[0.6875rem] text-fg-subtle">
        <span className="font-mono">{finding.weakness_id}</span>
        <span aria-hidden="true">·</span>
        <span>{finding.confidence} confidence</span>
        <span aria-hidden="true">·</span>
        <span>{finding.merged_observations} observation{finding.merged_observations === 1 ? "" : "s"} merged</span>
        <span aria-hidden="true">·</span>
        <span className="font-mono" title={finding.evidence_digest}>{finding.evidence_digest.slice(0, 12)}…</span>
      </p>
    </li>
  );
}

export function ReviewResults({ projectId, scanId, report }: { projectId: string; scanId: string; report: TracexReport }) {
  const needsReview = report.findings.filter((f) => f.needs_review).length;

  return (
    <>
      {report.partial && (
        <div className="mt-4 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
          <AlertTriangle size={15} aria-hidden="true" className="mt-0.5 shrink-0" />
          <p>This run is partial: at least one registered check did not run. The limitations below say which.</p>
        </div>
      )}

      <dl className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["Findings", String(report.findings.length)],
          ["Needs review", String(needsReview)],
          ["Checks executed", String(report.coverage.counts.executed ?? 0)],
          ["Checks skipped", String(report.coverage.counts.skipped ?? 0)],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border bg-surface px-3 py-2.5">
            <dt className="text-[0.6875rem] tracking-wide text-fg-subtle uppercase">{label}</dt>
            <dd className="mt-0.5 text-xl font-semibold tracking-tight">{value}</dd>
          </div>
        ))}
      </dl>

      <h2 id="findings-h" className="mt-8 text-sm font-semibold">Findings</h2>
      {report.findings.length === 0 ? (
        <p className="mt-2 flex items-center gap-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
          <ShieldAlert size={15} aria-hidden="true" className="text-ok" /> No findings in this run. The coverage below says what was checked.
        </p>
      ) : (
        <ul aria-labelledby="findings-h" className="mt-2 space-y-3">
          {report.findings.map((f) => <EvidenceCard key={f.finding_id} finding={f} />)}
        </ul>
      )}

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
                <td className="px-3 py-2 font-mono text-fg">{c.check_id}</td>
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
              <li key={n.check_id}><span className="font-mono text-fg">{n.check_id}</span>: {n.reason ?? "no reason recorded"}</li>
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

      {report.limitations.length > 0 && (
        <>
          <h2 id="limitations-h" className="mt-8 text-sm font-semibold">Limitations</h2>
          <ul aria-labelledby="limitations-h" className="mt-2 list-disc space-y-1 pl-5 text-xs text-fg-muted">
            {report.limitations.map((l) => <li key={l}>{l}</li>)}
          </ul>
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
