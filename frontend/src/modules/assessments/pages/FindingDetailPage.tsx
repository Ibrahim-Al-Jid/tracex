// Owner 2, B3: one finding of one review, with the evidence the review stored for it (REQ-010). The evidence is a
// locator and a content digest. The code around the line is in the report body, which the PDF prints, so this page
// points at it rather than pretending it does not exist.
import { ChevronRight, FileCode2 } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { DispositionBadge, PriorityBadge, SeverityBadge, ValidationBadge } from "../findings/FindingBadges";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { useSelectedReview } from "../history/ReviewSelector";
import { useFinding } from "../findings/hooks";
import { PriorityOverride } from "../findings/PriorityOverride";
import { DispositionControl } from "../findings/DispositionControl";
import { CodeBlock } from "../evidence/CodeBlock";
import { useProject } from "../../projects";
import { useReport } from "../reports/hooks";
import { FindingTitle } from "../findings/FindingTitle";
import { FindingEvidence } from "../findings/FindingEvidence";
import { locatorText } from "../evidence/locator";
import { formatDate } from "../../../shared/utilities/date";
import { ruleMeaning, ruleTitle } from "../findings/rule-names";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ProjectTabs } from "../../projects";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function FindingDetailPage() {
  const { projectId = "", findingId = "" } = useParams();
  const project = useProject(projectId);
  const { scans, scanId } = useSelectedReview(projectId);
  const finding = useFinding(projectId, scanId, findingId);
  // The suggested fix is in the review's report, keyed by the same finding id. It is read separately, and its absence
  // (a review whose report is not ready yet) only means this screen has no fix to show, never that there is none.
  const report = useReport(projectId, scanId);

  const backTo = scanId === "" ? `/projects/${projectId}/reviews` : `/projects/${projectId}/reviews/${scanId}`;
  // The first evidence row's locator is where the check looked; every row is listed further down.
  const first = finding.data?.evidence[0];
  const where = first === undefined ? null : locatorText(first.locator);
  const reported = report.data?.findings.find((f) => f.finding_id === findingId);
  const suggested = reported?.suggested_resolution ?? null;
  // The report's own words about the blocks it could not keep, shown as written rather than counted here.
  const blockNotes = report.data?.limitations?.filter((l) => l.toLowerCase().includes("code block")) ?? [];

  return (
    <section aria-labelledby="finding-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={backTo} className="inline-flex min-h-6 items-center hover:text-fg-muted">Review results</Link>
        <ChevronRight size={14} aria-hidden="true" />
        {/* The finding names itself, the way the heading does; its id is in provenance. */}
        <span aria-current="page" className="text-fg-muted">
          {ruleTitle(finding.data?.weakness_id ?? "") ?? "Finding"}
        </span>
      </nav>

      <PageHeader
        title={finding.isSuccess ? <FindingTitle weaknessId={finding.data.weakness_id} /> : "Finding"}
        titleId="finding-h"
        meta={
          finding.isSuccess && (
            <>
              <SeverityBadge value={finding.data.severity} />
              <PriorityBadge value={finding.data.priority} />
              <ValidationBadge value={finding.data.validation_state} />
              <DispositionBadge value={finding.data.disposition?.state ?? "open"} />
              <span className="font-mono text-xs text-fg-subtle">{finding.data.weakness_id}</span>
            </>
          )
        }
      />

      <ProjectTabs projectId={projectId} />

      {scanId === "" && scans.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading reviews…</p>}
      {scanId === "" && scans.isError && (
        <ErrorNotice className="tx-panel mt-4 p-4 text-sm" message={describeDisplayError(scans.error)} />
      )}
      {scanId === "" && scans.isSuccess && (
        <p className="tx-panel mt-4 p-4 text-sm text-fg-muted">
          This project has no review to read a finding from.
        </p>
      )}

      {scanId !== "" && finding.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading finding…</p>}

      {finding.error instanceof ApiError && finding.error.status === 404 && (
        <ErrorNotice className="mt-4 text-sm" tone="muted" live="status" message="This finding does not belong to this project or does not exist." />
      )}

      {finding.isError && !(finding.error instanceof ApiError && finding.error.status === 404) && (
        <ErrorNotice variant="banner" className="mt-4" message={describeDisplayError(finding.error)} onRetry={() => void finding.refetch()} />
      )}

      {finding.isSuccess && (
        <>
          <section aria-labelledby="finding-observation-h" className="tx-panel mt-5 p-5">
            <h2 id="finding-observation-h" className="text-base font-semibold">Observation</h2>
            {/* What the check observed, in the registry's own words. An unknown code has no sentence here, and says so. */}
            <p className="mt-3 max-w-prose text-sm text-fg-muted">
              {ruleMeaning(finding.data.weakness_id) ?? "This build has no description recorded for this check; the record below is what the review stored."}
            </p>
            {/* Where the check looked, in the words the rest of the app uses. A locator alone is not proof of exploitability. */}
            {where !== null && (
              <p className="mt-3 flex items-center gap-2 font-mono text-xs text-fg-muted">
                <FileCode2 size={14} aria-hidden="true" className="shrink-0 text-fg-subtle" />
                <span className="break-all">{where}</span>
              </p>
            )}
            {/* Which review this came from, said as a date when the report knows it, never as its id. */}
            <p className="mt-1 text-xs text-fg-subtle">
              {report.data ? `Reviewed ${formatDate(report.data.generated_at)}` : "This review"} ·{" "}
              {finding.data.observation_state.replace("_", " ")}
            </p>
            {suggested !== null && (
              <div className="mt-4 max-w-prose rounded-lg bg-surface-raised p-3">
                <p className="text-xs font-medium tracking-wide text-fg-subtle uppercase">Suggested fix</p>
                <p className="mt-1 text-sm text-fg-muted">{suggested}</p>
              </div>
            )}
          </section>

          {report.data !== undefined && (
            <section aria-labelledby="code-h" className="tx-panel mt-4 p-5">
              <h2 id="code-h" className="text-base font-semibold">Code</h2>
              <CodeBlock snippet={reported?.snippet} status={reported?.snippet_status} />
              {blockNotes.length > 0 && (
                <ul aria-label="Code block notes from the report" className="mt-3 space-y-1 text-xs text-fg-subtle">
                  {blockNotes.map((note) => (
                    <li key={note}>{note}</li>
                  ))}
                </ul>
              )}
            </section>
          )}

          <dl className="mt-4 grid grid-cols-2 gap-3 text-xs">
            <div className="tx-panel p-4">
              <dt className="text-fg-subtle">Confidence</dt>
              <dd className="mt-1 text-fg-muted">{finding.data.confidence ?? "not banded"}</dd>
            </div>
            <div className="tx-panel p-4">
              <dt className="text-fg-subtle">Risk score</dt>
              <dd className="mt-1 text-fg-muted">{finding.data.score === null ? "not scored" : finding.data.score.toFixed(2)}</dd>
            </div>
          </dl>

          {/* A person's own priority, next to what the review recorded, with the reason it was set for. */}
          <PriorityOverride projectId={projectId} scanId={scanId} findingId={finding.data.finding_id} priority={finding.data.priority} />

          {/* The decision in force on this finding, and the control that sets one. */}
          <DispositionControl
            projectId={projectId}
            scanId={scanId}
            findingId={finding.data.finding_id}
            disposition={finding.data.disposition}
          />

          {/* Provenance: the identifiers behind this finding, complete and one action away. */}
          <details className="tx-panel mt-4 px-4 py-2 text-xs text-fg-subtle">
            <summary className="inline-flex min-h-6 cursor-pointer items-center text-fg-muted">Technical provenance</summary>
            <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
              <div className="flex gap-2"><dt>Finding</dt><dd className="font-mono break-all">{finding.data.finding_id}</dd></div>
              <div className="flex gap-2"><dt>Occurrence</dt><dd className="font-mono break-all">{finding.data.occurrence_id}</dd></div>
              <div className="flex gap-2"><dt>Check</dt><dd className="font-mono break-all">{finding.data.weakness_id}</dd></div>
            </dl>
          </details>

          <FindingEvidence evidence={finding.data.evidence} projectId={projectId} scanId={scanId} />
        </>
      )}
    </section>
  );
}
