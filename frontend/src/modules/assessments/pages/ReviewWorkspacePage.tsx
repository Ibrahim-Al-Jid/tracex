// One review, one place to read it: what it found, what it covered and what it did not, at an address that names the
// review. The old report address redirects here, so a link someone saved still lands on the same run.
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { ChevronRight, Download } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import { ProjectTabs } from "../../projects";
import { Link, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { useProject } from "../../projects";
import { useReport } from "../reports/hooks";
import { ReviewResults } from "./ReviewResults";
import { SectionBoundary } from "../../../shared/ui/feedback/section-boundary";
import { formatDate } from "../../../shared/utilities/date";
import { exportReport, exportReportPdf, exportReportSarif } from "../reports/api";
import { useApiClient } from "../../../shared/api/useApiClient";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const statusTone: Record<string, BadgeTone> = {
  completed: "ok", partial: "warn", failed: "danger", running: "info", queued: "neutral", cancelled: "neutral",
};

/** The file a reader asked for. Each one is a download of the same stored review in a different shape. */
type ExportFormat = "json" | "pdf" | "sarif";

/**
 * The two ways a review has no stored report, in the words this page uses for them wherever it says so. The API answers
 * both with a 409 and its own code, and neither is a failure of the screen: the review is running, or it finished
 * without a report. So the export notice says the same thing the page says instead of calling the download failed.
 */
const NO_REPORT = {
  report_not_ready: "This review is still running. Its results appear here when it finishes.",
  no_report: "This review finished without a stored report, so there are no results to read.",
} as const;

/**
 * A 409 that says only this: there is no report to read or to export, which is a state of the review.
 *
 * The code has to be an own key of the map. `in` would answer true for `constructor`, `toString` or `valueOf`, which
 * every object inherits, so a failure carrying one of those would be shown as "no report yet" instead of as the
 * failure it is.
 */
function isNoReport(error: unknown): error is ApiError & { code: keyof typeof NO_REPORT } {
  return error instanceof ApiError && error.status === 409 && Object.hasOwn(NO_REPORT, error.code);
}

export function ReviewWorkspacePage() {
  const { projectId = "", scanId = "" } = useParams();
  const client = useApiClient();
  const project = useProject(projectId);
  const q = useReport(projectId, scanId);
  const download = useMutation({
    mutationFn: (format: ExportFormat) => (
      format === "pdf" ? exportReportPdf : format === "sarif" ? exportReportSarif : exportReport
    )(client, projectId, scanId),
  });
  const exporting = download.isPending ? download.variables : null;

  const breadcrumb = (
    <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
      <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
      <ChevronRight size={14} aria-hidden="true" />
      <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
      <ChevronRight size={14} aria-hidden="true" />
      <span aria-current="page" className="text-fg-muted">Review results</span>
    </nav>
  );

  if (q.isPending) return <LoadingBlock label="Loading the review…" rows={4} className="mt-4" />;
  if (q.error instanceof ApiError && q.error.status === 409) {
    return (
      <section aria-labelledby="review-h">
        {breadcrumb}
        <PageHeader title="Review results" titleId="review-h" />
        <ProjectTabs projectId={projectId} />
        <ErrorNotice
          variant="banner"
          tone="muted"
          live="status"
          className="mt-4"
          message={q.error.code === "report_not_ready" ? NO_REPORT.report_not_ready : NO_REPORT.no_report}
        />
        <p className="mt-3 text-xs">
          <Link to={`/projects/${projectId}/scans/${scanId}`} className="inline-flex min-h-6 items-center text-fg-muted underline hover:text-fg">
            See what this review is doing
          </Link>
        </p>
      </section>
    );
  }
  if (q.isError) {
    return (
      <section aria-labelledby="review-h">
        {breadcrumb}
        <PageHeader title="Review results" titleId="review-h" />
        <ProjectTabs projectId={projectId} />
        <ErrorNotice className="tx-panel mt-4 p-4 text-sm" message={describeDisplayError(q.error)} />
      </section>
    );
  }

  const r = q.data;

  return (
    <section aria-labelledby="review-h">
      {breadcrumb}

      <PageHeader
        title="Review results"
        titleId="review-h"
        meta={
          <>
            <Badge tone={statusTone[r.status] ?? "neutral"}>{r.status}</Badge>
            <span>Reviewed {formatDate(r.generated_at)}</span>
            {/* What this result is tied to, said in words a reader can act on. The exact values are one step away. */}
            <span aria-hidden="true">·</span>
            <span>{r.artifact_version_id ? "One source version" : "Source version not recorded"}</span>
          </>
        }
        actions={
          <>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/projects/${projectId}/scans/${scanId}`}>What this review did</Link>
          </Button>
          {/* Comparison is phase 4 and is not built. The entry point says so where a reader looks for it, rather than
              leaving them to conclude the product cannot compare two reviews at all. */}
          <Button variant="outline" size="sm" disabled title="Comparing two reviews is not built yet: it is phase 4 of the blueprint.">
            Compare with…
          </Button>
          <Button variant="outline" size="sm" disabled={download.isPending} onClick={() => download.mutate("json")}>
            {exporting === "json" ? "Exporting..." : "Export JSON"}
          </Button>
          {/* Beside the JSON export, because it is the same thing in another shape: the stored review, as SARIF. */}
          <Button variant="outline" size="sm" disabled={download.isPending} onClick={() => download.mutate("sarif")}>
            {exporting === "sarif" ? "Exporting SARIF..." : "Export SARIF"}
          </Button>
          <Button size="sm" disabled={download.isPending} onClick={() => download.mutate("pdf")}>
            <Download size={14} aria-hidden="true" /> {exporting === "pdf" ? "Exporting PDF..." : "Export PDF"}
          </Button>
          </>
        }
      />
      <p className="mt-2 text-xs text-fg-subtle">
        Comparing two reviews, and what changed between them, is not built yet: it is phase 4 of the blueprint and the
        review you are reading is the only one this screen can show. <Link to={`/projects/${projectId}/reviews`} className="underline hover:text-fg-muted">Every review of this project</Link> is one step away.
      </p>
      <ProjectTabs projectId={projectId} />
      {download.isError && (isNoReport(download.error) ? (
        // Nothing to export is a state of the review, not a failed download: it is announced politely, coloured as a
        // state rather than a failure, and there is nothing to try again until the review produces a report.
        <ErrorNotice
          tone="muted"
          live="status"
          className="mt-2 text-xs"
          message={`${NO_REPORT[download.error.code]} There is no ${download.variables?.toUpperCase()} file to download.${download.error.requestId === null ? "" : ` (ref ${download.error.requestId})`}`}
        />
      ) : (
        // The server's message, not a sentence about it: a 409 report_integrity says which blocks could not be proved,
        // and "try again" is offered only when the API says the failure is retryable, so a refusal is not a button.
        <ErrorNotice
          variant={download.error instanceof ApiError && download.error.retryable ? "banner" : "inline"}
          className="mt-2 text-xs"
          message={`The ${download.variables?.toUpperCase()} export could not be downloaded. ${describeDisplayError(download.error)}`}
          onRetry={download.error instanceof ApiError && download.error.retryable
            ? () => download.mutate(download.variables ?? "json")
            : undefined}
        />
      ))}

      <details className="tx-panel mt-4 px-4 py-2 text-xs text-fg-subtle">
        <summary className="min-h-6 cursor-pointer pt-1 text-fg-muted">Source and provenance</summary>
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 pb-2 sm:grid-cols-2">
          <div className="flex gap-2"><dt>Review</dt><dd className="font-mono break-all">{r.scan_id}</dd></div>
          <div className="flex gap-2"><dt>Run</dt><dd className="font-mono break-all">{r.run_id}</dd></div>
          <div className="flex gap-2 sm:col-span-2">
            <dt>Source version</dt>
            <dd className="font-mono break-all">{r.artifact_version_id ?? "not recorded by this report"}</dd>
          </div>
          <div className="flex gap-2 sm:col-span-2">
            <dt>Check names</dt>
            <dd>Names come from this version of TraceX. This report stores check identifiers.</dd>
          </div>
          <div className="flex gap-2 sm:col-span-2">
            <dt>Snapshot digest</dt>
            <dd className="font-mono break-all">{r.snapshot_digest}</dd>
          </div>
        </dl>
      </details>

      {/* The results have their own boundary: a section that throws leaves the header, the export actions and the way
          back to the review in place, instead of replacing the page with an error. */}
      <SectionBoundary label="The results of this review">
        <ReviewResults projectId={projectId} scanId={scanId} report={r} />
      </SectionBoundary>
    </section>
  );
}
