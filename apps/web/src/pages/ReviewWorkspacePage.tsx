// One review, one place to read it: what it found, what it covered and what it did not, at an address that names the
// review. The old report address redirects here, so a link someone saved still lands on the same run.
import { ChevronRight, Download } from "lucide-react";
import { useState } from "react";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { useProject } from "../features/projects/hooks";
import { useReport } from "../features/reports/hooks";
import { ReviewResults } from "../features/reviews/ReviewResults";
import { formatDate } from "../lib/date";
import { downloadDocument } from "../lib/download";
import { describeError } from "../lib/errors";

const statusTone: Record<string, BadgeTone> = {
  completed: "ok", partial: "warn", failed: "danger", running: "info", queued: "neutral", cancelled: "neutral",
};

export function ReviewWorkspacePage() {
  const { projectId = "", scanId = "" } = useParams();
  const project = useProject(projectId);
  const q = useReport(projectId, scanId);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const breadcrumb = (
    <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
      <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
      <ChevronRight size={12} aria-hidden="true" />
      <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
      <ChevronRight size={12} aria-hidden="true" />
      <span aria-current="page" className="text-fg-muted">Review results</span>
    </nav>
  );

  if (q.isPending) return <><p role="status">Loading…</p></>;
  if (q.error instanceof ApiError && q.error.status === 409) {
    return (
      <section aria-labelledby="review-h">
        {breadcrumb}
        <h1 id="review-h" className="mt-2 text-2xl font-semibold tracking-tight">Review results</h1>
        <p role="alert" className="mt-3 text-sm text-fg-muted">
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
        <h1 id="review-h" className="mt-2 text-2xl font-semibold tracking-tight">Review results</h1>
        <p role="alert" className="mt-3 text-sm text-danger">{describeError(q.error)}</p>
      </section>
    );
  }

  const r = q.data;

  return (
    <section aria-labelledby="review-h">
      {breadcrumb}

      {/* The project's sections, on every project screen: results are one of them, not a place outside them. */}
      <ProjectTabs projectId={projectId} />
      {/* Provenance: which run, which source version and which snapshot digest these results came from. */}
      <details className="mt-3 text-[0.6875rem] text-fg-subtle">
        <summary className="inline-flex min-h-6 cursor-pointer items-center text-fg-muted">Source and provenance</summary>
        <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
          <div className="flex gap-2"><dt>Review</dt><dd className="font-mono break-all">{r.scan_id}</dd></div>
          <div className="flex gap-2"><dt>Run</dt><dd className="font-mono break-all">{r.run_id}</dd></div>
          <div className="flex gap-2 sm:col-span-2">
            <dt>Source version</dt>
            <dd className="font-mono break-all">{r.artifact_version_id ?? "not recorded by this report"}</dd>
          </div>
          <div className="flex gap-2 sm:col-span-2">
            <dt>Snapshot digest</dt>
            <dd className="font-mono break-all">{r.snapshot_digest}</dd>
          </div>
        </dl>
      </details>

      <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="review-h" className="text-2xl font-semibold tracking-tight">Review results</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
            <Badge tone={statusTone[r.status] ?? "neutral"}>{r.status}</Badge>
            <span>Reviewed {formatDate(r.generated_at)}</span>
            {/* What this result is tied to, said in words a reader can act on. The exact values are one step away. */}
            <span aria-hidden="true">·</span>
            <span>{r.artifact_version_id ? "One source version" : "Source version not recorded"}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" asChild>
            <Link to={`/projects/${projectId}/scans/${scanId}`}>What this review did</Link>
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

      <ReviewResults projectId={projectId} scanId={scanId} report={r} />
    </section>
  );
}
