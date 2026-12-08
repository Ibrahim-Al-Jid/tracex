import { ReportLimitations } from "../reports/ReportLimitations";
// Owner 2, M6 (proposal item 2): what one review covered and the files it read, on one screen. The review is named in
// the address and its source version comes from the report itself, so the screen cannot drift onto another snapshot
// while a reader is looking at it: there is no snapshot picker here, only the review's own source.
import { AlertTriangle, ChevronRight, FileSearch } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { PageHeader } from "../../../shared/components/page-header";
import { ProjectTabs } from "../../projects/ProjectTabs";
import { useProject } from "../../projects/hooks";
import { useInventory } from "../../intake/archive/hooks";
import { CoverageChecksTable } from "./CoverageChecksTable";
import { CoverageFiles } from "./CoverageFiles";
import { ReviewSelector, useSelectedReview } from "../history/ReviewSelector";
import { useReport } from "../reports/hooks";
import { coverageSentence } from "./coverage-summary";
import { checkLabel } from "../findings/rule-names";
import { describeError } from "../../../shared/utilities/errors";
export function CoveragePage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const { scans, items, scanId, choose } = useSelectedReview(projectId);
  const report = useReport(projectId, scanId);
  // Pinned: the version the review says it read, never the newest upload. A report that predates the field has no
  // version, and then this screen says so instead of showing a different snapshot's files.
  const versionId = report.data?.artifact_version_id ?? "";
  const inventory = useInventory(projectId, versionId);
  const records = report.data?.coverage.records ?? [];
  const missingReport = report.error instanceof ApiError && report.error.code === "no_report";
  const pendingReport = report.error instanceof ApiError && report.error.code === "report_not_ready";

  return (
    <section aria-labelledby="coverage-page-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Coverage and files</span>
      </nav>

      <PageHeader
        title="Coverage and files"
        titleId="coverage-page-h"
        meta="What one review checked, what it did not, and the files it read from the source it named."
        actions={items.length > 0 && <ReviewSelector scans={items} value={scanId} onChange={choose} />}
      />

      <ProjectTabs projectId={projectId} />

      {scans.isPending && scanId === "" && <p role="status" className="mt-5 text-sm text-fg-muted">Loading reviews…</p>}
      {scans.isError && scanId === "" && (
        <p role="alert" className="tx-panel mt-5 p-4 text-sm text-danger">{describeError(scans.error)}</p>
      )}
      {scans.isSuccess && items.length === 0 && scanId === "" && (
        <EmptyState
          icon={<FileSearch size={20} />}
          title="This project has no reviews yet"
          line="Coverage is recorded by the review that ran the checks."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
            </Button>
          }
        />
      )}

      {scanId !== "" && report.isPending && <p role="status" className="mt-6 text-sm text-fg-muted">Loading this review's coverage…</p>}
      {(missingReport || pendingReport) && (
        <div role="status" className="tx-panel mt-6 p-4 text-sm text-fg-muted">
          <p>{missingReport ? "This review finished without publishing coverage. Open the review to see what stopped it." :
            "This review is still running. Coverage will be available when it publishes a report."}</p>
          <Button asChild variant="outline" size="sm" className="mt-3">
            <Link to={`/projects/${projectId}/scans/${scanId}`}>Open review status</Link>
          </Button>
        </div>
      )}
      {report.isError && !missingReport && !pendingReport && (
        <div role="alert" className="mt-6 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(report.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void report.refetch()}>Try again</Button>
        </div>
      )}

      {report.isSuccess && (
        <>
          {/* A partial run says so here in the same words the results screen uses, so the two screens agree. */}
          {report.data.partial && (
            <div className="mt-6 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
              <AlertTriangle size={16} aria-hidden="true" className="mt-0.5 shrink-0" />
              <p>This run is partial: at least one registered check did not run. The limitations in the summary say which.</p>
            </div>
          )}

          {/* What ran and what did not, first: a list of files answers a different question from this one. */}
          <div className="tx-panel mt-5 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm font-medium">{coverageSentence(records)}</p>
              <Button asChild variant="outline" size="sm">
                <Link to={`/projects/${projectId}/reviews/${scanId}`}>Open review results</Link>
              </Button>
            </div>
            <ReportLimitations limitations={report.data.limitations} />
          </div>

          <h2 id="checks-h" className="mt-6 text-base font-semibold">Checks</h2>
          {records.length === 0 ? (
            <p className="mt-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
              This review recorded no check outcomes, so nothing here says a check ran.
            </p>
          ) : (
            <CoverageChecksTable records={records} headingId="checks-h" reasonHeading="Why" unsupportedTone="neutral" />
          )}

          {report.data.not_applicable.length > 0 && (
            <>
              <h2 id="na-h" className="mt-6 text-sm font-semibold">Nothing to check</h2>
              <p className="mt-1 text-xs text-fg-subtle">Checks that had nothing to look at in this source. They are not failures.</p>
              <ul aria-labelledby="na-h" className="mt-2 space-y-1 text-xs text-fg-muted">
                {report.data.not_applicable.map((n) => (
                  <li key={n.check_id}>
                    <span className="text-fg">{checkLabel(n.check_id)}</span>: {n.reason ?? "no reason recorded"}{" "}
                    <span className="font-mono text-xs text-fg-subtle">{n.check_id}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          <CoverageFiles report={report.data} inventory={inventory} />

        </>
      )}
    </section>
  );
}
