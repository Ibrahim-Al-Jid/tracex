// Owner 2, B3: the report screen (TRX-06). Everything here comes from the stored report; nothing is recomputed.
import { AlertTriangle, ChevronRight, Download, FileCode2, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, type ReportFinding } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { useProject } from "../features/projects/hooks";
import { useReport } from "../features/reports/hooks";
import { formatDate } from "../lib/date";
import { downloadDocument } from "../lib/download";
import { describeError } from "../lib/errors";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};

const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };

const coverageTone: Record<string, BadgeTone> = {
  executed: "ok", skipped: "warn", not_applicable: "neutral", unsupported: "warn", failed: "danger", budget_limited: "warn",
};

function locatorLabel(f: ReportFinding): string {
  const path = typeof f.locator.path === "string" ? f.locator.path : null;
  const start = typeof f.locator.start_line === "number" ? f.locator.start_line : null;
  const end = typeof f.locator.end_line === "number" ? f.locator.end_line : null;
  if (path === null) return Object.entries(f.locator).map(([k, v]) => `${k}: ${String(v)}`).join(", ");
  if (start === null) return path;
  return `${path}:${start}${end !== null && end !== start ? `-${end}` : ""}`;
}

function EvidenceCard({ finding }: { finding: ReportFinding }) {
  return (
    <li className="rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2">
            <Badge tone={severityTone[finding.severity] ?? "neutral"}>{finding.severity}</Badge>
            <span className="font-mono text-xs text-fg">{finding.weakness_id}</span>
            {finding.needs_review && <Badge tone="warn">Needs review</Badge>}
            <Badge tone={priorityTone[finding.priority] ?? "neutral"}>{finding.priority}</Badge>
          </p>
          <p className="mt-2 flex items-center gap-2 font-mono text-xs text-fg-muted">
            <FileCode2 size={13} aria-hidden="true" className="shrink-0 text-fg-subtle" />
            <span className="break-all">{locatorLabel(finding)}</span>
          </p>
        </div>
        <span className="text-[0.6875rem] tracking-wide text-fg-subtle uppercase">{finding.lifecycle}</span>
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-fg-subtle">Confidence</dt>
          <dd className="text-fg-muted">{finding.confidence}</dd>
        </div>
        <div>
          <dt className="text-fg-subtle">Evidence</dt>
          <dd className="text-fg-muted">{finding.evidence.length} entr{finding.evidence.length === 1 ? "y" : "ies"}</dd>
        </div>
        <div>
          <dt className="text-fg-subtle">Merged</dt>
          <dd className="text-fg-muted">{finding.merged_observations} observation{finding.merged_observations === 1 ? "" : "s"}</dd>
        </div>
        <div className="col-span-2 sm:col-span-1">
          <dt className="text-fg-subtle">Revision</dt>
          <dd className="truncate font-mono text-fg-muted" title={finding.evidence_digest}>{finding.evidence_digest.slice(0, 12)}…</dd>
        </div>
      </dl>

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
              <span className="min-w-0 break-all font-mono">{JSON.stringify(e.locator)}</span>
              {/* One digest, one presentation: twelve characters and an ellipsis, the whole value on hover. */}
              <span className="font-mono" title={e.content_digest}>{e.content_digest.slice(0, 12)}…</span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

export function ReportPage() {
  const { projectId = "", scanId = "" } = useParams();
  const project = useProject(projectId);
  const q = useReport(projectId, scanId);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  if (q.isPending) return <p role="status">Loading…</p>;
  if (q.error instanceof ApiError && q.error.status === 409) {
    return (
      <p role="alert" className="text-sm text-fg-muted">
        {q.error.code === "report_not_ready" ? "This scan is still running. The report appears when it finishes." : "This scan finished without a stored report."}
      </p>
    );
  }
  if (q.isError) return <p role="alert">{describeError(q.error)}</p>;

  const r = q.data;
  const needsReview = r.findings.filter((f) => f.needs_review).length;

  return (
    <section aria-labelledby="report-h">
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/scans/${scanId}`} className="inline-flex min-h-6 items-center font-mono hover:text-fg-muted">{scanId}</Link>
      </nav>

      <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="report-h" className="text-2xl font-semibold tracking-tight">Report</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
            <Badge tone={r.status === "completed" ? "ok" : "warn"}>{r.status}</Badge>
            <span>Generated {formatDate(r.generated_at)}</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono">snapshot {r.snapshot_digest.slice(0, 12)}…</span>
            <span aria-hidden="true">·</span>
            <span className="font-mono">{r.schema_version}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
        {/* The explorer is where a reader checks the rows behind a finding, so the report hands them straight to it. */}
        <Button variant="outline" size="sm" asChild>
          <Link to={`/projects/${projectId}/evidence?review=${encodeURIComponent(scanId)}`}>Open the evidence explorer</Link>
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={exporting}
          onClick={() => {
            setExportError(null);
            setExporting(true);
            downloadDocument(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/export`, `tracex-${scanId}.json`)
              .catch(() => setExportError("The export could not be downloaded. Try again."))
              .finally(() => setExporting(false));
          }}
        >
          <Download size={13} aria-hidden="true" /> {exporting ? "Exporting..." : "Export JSON"}
        </Button>
        </div>
      </div>
      {exportError && <p role="alert" className="mt-2 text-xs text-danger">{exportError}</p>}

      {r.partial && (
        <div className="mt-4 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
          <AlertTriangle size={15} aria-hidden="true" className="mt-0.5 shrink-0" />
          <p>This run is partial: at least one registered check did not run. The limitations below say which.</p>
        </div>
      )}

      <dl className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["Findings", String(r.findings.length)],
          ["Needs review", String(needsReview)],
          ["Checks executed", String(r.coverage.counts.executed ?? 0)],
          ["Checks skipped", String(r.coverage.counts.skipped ?? 0)],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-border bg-surface px-3 py-2.5">
            <dt className="text-[0.6875rem] tracking-wide text-fg-subtle uppercase">{label}</dt>
            <dd className="mt-0.5 text-xl font-semibold tracking-tight">{value}</dd>
          </div>
        ))}
      </dl>

      <h2 id="findings-h" className="mt-8 text-sm font-semibold">Findings</h2>
      {r.findings.length === 0 ? (
        <p className="mt-2 flex items-center gap-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
          <ShieldAlert size={15} aria-hidden="true" className="text-ok" /> No findings in this run. The coverage below says what was checked.
        </p>
      ) : (
        <ul aria-labelledby="findings-h" className="mt-2 space-y-3">
          {r.findings.map((f) => <EvidenceCard key={f.finding_id} finding={f} />)}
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
            {r.coverage.records.map((c) => (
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

      {r.not_applicable.length > 0 && (
        <>
          <h2 id="not-applicable-h" className="mt-8 text-sm font-semibold">Not applicable</h2>
          <p className="mt-1 text-xs text-fg-subtle">Checks that had nothing to look at in this snapshot. They are not failures.</p>
          <ul aria-labelledby="not-applicable-h" className="mt-2 space-y-1 text-xs text-fg-muted">
            {r.not_applicable.map((n) => (
              <li key={n.check_id}><span className="font-mono text-fg">{n.check_id}</span>: {n.reason ?? "no reason recorded"}</li>
            ))}
          </ul>
        </>
      )}

      {r.exclusions.length > 0 && (
        <>
          <h2 id="exclusions-h" className="mt-8 text-sm font-semibold">Exclusions</h2>
          <p className="mt-1 text-xs text-fg-subtle">Paths the review did not read.</p>
          <ul aria-labelledby="exclusions-h" className="mt-2 space-y-1 text-xs text-fg-muted">
            {r.exclusions.map((e) => (
              <li key={`${e.path}:${e.reason}`}><span className="font-mono break-all text-fg">{e.path}</span>: <span className="font-mono">{e.reason}</span></li>
            ))}
          </ul>
        </>
      )}

      {r.model && (
        <>
          <h2 id="model-h" className="mt-8 text-sm font-semibold">Model use</h2>
          <p className="mt-2 text-xs text-fg-muted">
            {r.model.provider} ({r.model.models.join(", ") || "no model named"}): {r.model.calls} call{r.model.calls === 1 ? "" : "s"},{" "}
            {r.model.charged_tokens.toLocaleString()} tokens{r.model.stopped ? ", stopped at the budget" : ""}.
          </p>
        </>
      )}

      {r.limitations.length > 0 && (
        <>
          <h2 id="limitations-h" className="mt-8 text-sm font-semibold">Limitations</h2>
          <ul aria-labelledby="limitations-h" className="mt-2 list-disc space-y-1 pl-5 text-xs text-fg-muted">
            {r.limitations.map((l) => <li key={l}>{l}</li>)}
          </ul>
        </>
      )}
    </section>
  );
}
