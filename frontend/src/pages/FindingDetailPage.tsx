// Owner 2, B3: one finding of one review, with the evidence the review stored for it (REQ-010). The evidence is a
// locator and a content digest. The code around the line is in the report body, which the PDF prints, so this page
// points at it rather than pretending it does not exist.
import { ChevronRight, FileCode2 } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { PageHeader } from "../components/ui/page-header";
import { useSelectedReview } from "../features/findings/ReviewSelector";
import { useFinding } from "../features/findings/hooks";
import { PriorityOverride } from "../features/findings/PriorityOverride";
import { CodeBlock } from "../features/reviews/CodeBlock";
import { useProject } from "../features/projects/hooks";
import { useReport } from "../features/reports/hooks";
import { FindingTitle } from "../features/reviews/FindingTitle";
import { groupEvidenceByLocation } from "../features/reviews/evidence-groups";
import { locatorText } from "../features/reviews/locator";
import { formatDate } from "../lib/date";
import { ruleMeaning, ruleTitle } from "../features/reviews/rule-names";
import { describeError } from "../lib/errors";
import { ProjectTabs } from "../features/projects/ProjectTabs";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};
const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };
const validationTone: Record<string, BadgeTone> = { validated: "ok", needs_review: "warn", rejected: "neutral" };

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
  const groups = groupEvidenceByLocation(finding.data?.evidence ?? []);
  const reported = report.data?.findings.find((f) => f.finding_id === findingId);
  const suggested = reported?.suggested_resolution ?? null;
  // The report's own words about the blocks it could not keep, shown as written rather than counted here.
  const blockNotes = report.data?.limitations.filter((l) => l.toLowerCase().includes("code block")) ?? [];

  return (
    <section aria-labelledby="finding-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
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
              <Badge tone={severityTone[finding.data.severity] ?? "neutral"}>{finding.data.severity}</Badge>
              <Badge tone={priorityTone[finding.data.priority] ?? "neutral"}>{finding.data.priority}</Badge>
              <Badge tone={validationTone[finding.data.validation_state] ?? "neutral"}>
                {finding.data.validation_state === "needs_review" ? "Needs review" : finding.data.validation_state}
              </Badge>
              <span className="font-mono text-xs text-fg-subtle">{finding.data.weakness_id}</span>
            </>
          )
        }
      />

      <ProjectTabs projectId={projectId} />

      {scanId === "" && scans.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading reviews…</p>}
      {scanId === "" && scans.isError && (
        <p role="alert" className="tx-panel mt-4 p-4 text-sm text-danger">{describeError(scans.error)}</p>
      )}
      {scanId === "" && scans.isSuccess && (
        <p className="tx-panel mt-4 p-4 text-sm text-fg-muted">
          This project has no review to read a finding from.
        </p>
      )}

      {scanId !== "" && finding.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading finding…</p>}

      {finding.error instanceof ApiError && finding.error.status === 404 && (
        <p role="alert" className="mt-4 text-sm text-fg-muted">This finding does not belong to this project or does not exist.</p>
      )}

      {finding.isError && !(finding.error instanceof ApiError && finding.error.status === 404) && (
        <div role="alert" className="mt-4 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(finding.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void finding.refetch()}>Try again</Button>
        </div>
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

          {/* Provenance: the identifiers behind this finding, complete and one action away. */}
          <details className="tx-panel mt-4 px-4 py-2 text-xs text-fg-subtle">
            <summary className="inline-flex min-h-6 cursor-pointer items-center text-fg-muted">Technical provenance</summary>
            <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
              <div className="flex gap-2"><dt>Finding</dt><dd className="font-mono break-all">{finding.data.finding_id}</dd></div>
              <div className="flex gap-2"><dt>Occurrence</dt><dd className="font-mono break-all">{finding.data.occurrence_id}</dd></div>
              <div className="flex gap-2"><dt>Check</dt><dd className="font-mono break-all">{finding.data.weakness_id}</dd></div>
            </dl>
          </details>

          <section aria-labelledby="evidence-h" className="mt-6">
            <h2 id="evidence-h" className="text-base font-semibold">Evidence</h2>
            <p className="mt-0.5 max-w-prose text-xs text-fg-subtle">
              Where the check looked, and a digest of exactly what it read. This page carries the location and the
              digest; the code around the line is in the report you can download, and its PDF prints it.
            </p>

            {groups.length === 0 ? (
              <p className="mt-3 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
                This finding carries no evidence rows, so there is no location to check. Treat it as unproven rather than
                as something you can verify.
              </p>
            ) : (
              <ul className="mt-3 space-y-2">
                {groups.map((group) => (
                  <li key={group.location} className="tx-panel p-4">
                    <p className="flex flex-wrap items-center gap-2">
                      <FileCode2 size={14} aria-hidden="true" className="shrink-0 text-fg-subtle" />
                      <span className="min-w-0 break-all font-mono text-xs text-fg-muted">{group.location}</span>
                      <span className="ml-auto text-xs text-fg-subtle">
                        {group.rows.length} {group.rows.length === 1 ? "observation" : "observations"} at this location
                      </span>
                    </p>
                    <ul className="mt-2 space-y-1.5 border-t border-border pt-2">
                      {group.rows.map((e) => (
                        <li key={e.id} className="flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
                          <span className="font-mono">{e.source_kind}</span>
                          {/* One digest, one presentation: twelve characters and an ellipsis, the whole value on hover. */}
                          <span className="font-mono" title={e.content_digest}>{e.content_digest.slice(0, 12)}…</span>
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
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </section>
  );
}
