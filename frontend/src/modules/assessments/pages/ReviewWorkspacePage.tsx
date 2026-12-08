// One review, one place to read it: what it found, what it covered and what it did not, at an address that names the
// review. The old report address redirects here, so a link someone saved still lands on the same run.
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { ChevronRight, Download } from "lucide-react";
import { useState } from "react";
import { ProjectTabs } from "../../projects/ProjectTabs";
import { Link, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { PageHeader } from "../../../shared/components/page-header";
import { useProject } from "../../projects/hooks";
import { useReport } from "../reports/hooks";
import { ReviewResults } from "./ReviewResults";
import { formatDate } from "../../../shared/utilities/date";
import { exportReport, exportReportPdf } from "../reports/api";
import { useApiClient } from "../../../shared/api/useApiClient";
import { describeError } from "../../../shared/utilities/errors";

const statusTone: Record<string, BadgeTone> = {
  completed: "ok", partial: "warn", failed: "danger", running: "info", queued: "neutral", cancelled: "neutral",
};

export function ReviewWorkspacePage() {
  const { projectId = "", scanId = "" } = useParams();
  const client = useApiClient();
  const project = useProject(projectId);
  const q = useReport(projectId, scanId);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<"json" | "pdf" | null>(null);

  async function download(format: "json" | "pdf") {
    setExportError(null);
    setExporting(format);
    try {
      await (format === "pdf" ? exportReportPdf : exportReport)(client, projectId, scanId);
    } catch {
      setExportError(`The ${format.toUpperCase()} export could not be downloaded. Try again.`);
    } finally {
      setExporting(null);
    }
  }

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
        <p role="alert" className="tx-panel mt-4 p-4 text-sm text-fg-muted">
          {q.error.code === "report_not_ready"
            ? "This review is still running. Its results appear here when it finishes."
            : "This review finished without a stored report, so there are no results to read."}
        </p>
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
        <p role="alert" className="tx-panel mt-4 p-4 text-sm text-danger">{describeError(q.error)}</p>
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
          <Button variant="outline" size="sm" disabled={exporting !== null} onClick={() => void download("json")}>
            {exporting === "json" ? "Exporting..." : "Export JSON"}
          </Button>
          <Button size="sm" disabled={exporting !== null} onClick={() => void download("pdf")}>
            <Download size={14} aria-hidden="true" /> {exporting === "pdf" ? "Exporting PDF..." : "Export PDF"}
          </Button>
          </>
        }
      />
      <ProjectTabs projectId={projectId} />
      {exportError && <p role="alert" className="mt-2 text-xs text-danger">{exportError}</p>}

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

      <ReviewResults projectId={projectId} scanId={scanId} report={r} />
    </section>
  );
}
