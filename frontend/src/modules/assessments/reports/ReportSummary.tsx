import { ReportLimitations } from "./ReportLimitations";
import { AlertTriangle, ArrowUpRight, ScrollText } from "lucide-react";
import { Link } from "react-router";
import type { TracexReport } from "./api";

export function ReportSummary({ projectId, scanId, report }: { projectId: string; scanId: string; report: TracexReport }) {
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
            <ReportLimitations limitations={report.limitations} />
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
    </>
  );
}

export function ModelUsageSummary({ model }: { model: TracexReport["model"] }) {
  if (!model) return null;
  return (
    <>
      <h2 id="model-h" className="mt-8 text-sm font-semibold">Model use</h2>
      <p className="mt-2 text-xs text-fg-muted">
        {model.provider} ({model.models.join(", ") || "no model named"}): {model.calls} call{model.calls === 1 ? "" : "s"},{" "}
        {model.charged_tokens.toLocaleString()} tokens{model.stopped ? ", stopped at the budget" : ""}.
      </p>
    </>
  );
}
