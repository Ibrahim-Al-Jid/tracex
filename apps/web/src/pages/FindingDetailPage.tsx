// Owner 2, B3: one finding of one review, with the evidence the review stored for it (REQ-010). The evidence is a
// locator and a content digest, never a source snippet, so nothing here can show code the review did not keep.
import { ChevronRight } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { useSelectedReview } from "../features/findings/ReviewSelector";
import { useFinding } from "../features/findings/hooks";
import { useProject } from "../features/projects/hooks";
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
  const { items, scanId } = useSelectedReview(projectId);
  const finding = useFinding(projectId, scanId, findingId);

  const backTo = `/projects/${projectId}/findings${scanId === "" ? "" : `?review=${scanId}`}`;

  return (
    <section aria-labelledby="finding-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={backTo} className="inline-flex min-h-6 items-center hover:text-fg-muted">Findings</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="font-mono text-fg-muted">{finding.data?.weakness_id ?? "Finding"}</span>
      </nav>

      {items.length === 0 && scanId === "" && (
        <p className="mt-4 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
          This project has no review to read a finding from.
        </p>
      )}

      <ProjectTabs projectId={projectId} />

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
          <div className="mt-2">
            <h1 id="finding-h" className="flex flex-wrap items-center gap-2 text-2xl font-semibold tracking-tight">
              <span className="font-mono">{finding.data.weakness_id}</span>
              <Badge tone={severityTone[finding.data.severity] ?? "neutral"}>{finding.data.severity}</Badge>
              <Badge tone={validationTone[finding.data.validation_state] ?? "neutral"}>{finding.data.validation_state.replace("_", " ")}</Badge>
            </h1>
            <p className="mt-1 text-xs text-fg-subtle">Review {scanId} · {finding.data.observation_state.replace("_", " ")}</p>
          </div>

          <dl className="mt-5 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
            <div>
              <dt className="text-fg-subtle">Priority</dt>
              <dd className="mt-1"><Badge tone={priorityTone[finding.data.priority] ?? "neutral"}>{finding.data.priority}</Badge></dd>
            </div>
            <div>
              <dt className="text-fg-subtle">Confidence</dt>
              <dd className="mt-1 text-fg-muted">{finding.data.confidence ?? "not banded"}</dd>
            </div>
            <div>
              <dt className="text-fg-subtle">Risk score</dt>
              <dd className="mt-1 text-fg-muted">{finding.data.score === null ? "not scored" : finding.data.score.toFixed(2)}</dd>
            </div>
            <div>
              <dt className="text-fg-subtle">Finding</dt>
              <dd className="mt-1 font-mono text-[0.6875rem] break-all text-fg-muted">{finding.data.finding_id}</dd>
            </div>
          </dl>

          <section aria-labelledby="evidence-h" className="mt-6">
            <h2 id="evidence-h" className="text-sm font-semibold">Evidence</h2>
            <p className="mt-0.5 text-xs text-fg-subtle">
              A locator says where in the snapshot the check looked; the digest names the exact bytes it read.
            </p>
            <ul className="mt-3 space-y-2">
              {finding.data.evidence.map((e) => (
                <li key={e.id} className="rounded-lg border border-border bg-surface p-3">
                  <p className="flex flex-wrap items-center gap-2 text-[0.6875rem] text-fg-subtle">
                    <span className="font-mono">{e.source_kind}</span>
                    <span className="font-mono">sha256:{e.content_digest.slice(0, 16)}…</span>
                  </p>
                  <p className="mt-1 font-mono text-xs break-all text-fg-muted">{JSON.stringify(e.locator)}</p>
                  <p className="mt-1 font-mono text-[0.6875rem] break-all text-fg-subtle" title={e.content_digest}>{e.content_digest}</p>
                </li>
              ))}
              {finding.data.evidence.length === 0 && <li className="text-sm text-fg-muted">This finding carries no evidence rows.</li>}
            </ul>
          </section>
        </>
      )}
    </section>
  );
}
