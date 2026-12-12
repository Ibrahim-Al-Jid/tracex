import { useId, useState } from "react";
import { Dialog } from "../../../shared/ui/overlays/dialog";
// Owner 2, B2: one scan, stage by stage (TRX-05).
import { CheckCircle2, ChevronRight } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { Badge } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { useProject } from "../../projects";
import { ProjectTabs } from "../../projects";
import { useCancelScan, useScanStatus } from "../execution/hooks";
import { AgentActivity, runTone } from "../execution/AgentActivity";
import { ToolRuns } from "../execution/ToolRuns";
import { ScanProgress } from "../execution/ScanProgress";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function ScanDetailPage() {
  const { projectId = "", scanId = "" } = useParams();
  const project = useProject(projectId);
  const q = useScanStatus(projectId, scanId);
  const cancel = useCancelScan(projectId, scanId);
  const [confirmingScan, setConfirmingScan] = useState<string | null>(null);
  const cancelHeading = useId();

  // The page's own shape while it loads: a header line, the tabs, and the activity panel with its rows. A bare
  // "Loading…" jumped the layout on every arrival, so the review appeared to move when it had not.
  if (q.isPending) {
    return (
      <section aria-busy="true">
        <p role="status" className="sr-only">Loading this review…</p>
        <div aria-hidden="true" className="animate-pulse">
          <div className="h-3 w-40 rounded-sm bg-surface-raised" />
          <div className="mt-4 h-7 w-64 rounded-sm bg-surface-raised" />
          <div className="mt-3 h-3 w-52 rounded-sm bg-surface-raised" />
          <div className="mt-6 flex gap-2">
            {[0, 1, 2, 3].map((i) => <div key={i} className="h-4 w-20 rounded-sm bg-surface-raised" />)}
          </div>
          <div className="tx-panel mt-5 px-5 py-4">
            <div className="h-3 w-32 rounded-sm bg-surface-raised" />
            <div className="mt-4 space-y-3">
              {[0, 1, 2].map((i) => <div key={i} className="h-4 w-full rounded-sm bg-surface-raised" />)}
            </div>
          </div>
        </div>
      </section>
    );
  }
  if (q.error instanceof ApiError && q.error.status === 404) {
    return <ErrorNotice message="This scan does not exist or you do not have access." live="status" />;
  }
  if (q.isError) return <ErrorNotice message={describeDisplayError(q.error)} />;

  const s = q.data;
  const failureCode = s.failure?.code ?? s.failure?.reason_code;
  // The human label lives on the stage row, not on the failure object, so the stage is named by looking it up. An older
  // payload carries a reason code and no stage at all, and then the sentence names no stage rather than an invented one.
  const failedStage = s.stages.find((stage) => stage.stage === s.failure?.stage);
  const stageName = failedStage?.label ?? s.failure?.stage;
  const failureSentence = `The review failed${stageName ? ` at ${stageName}` : ""}${
    s.failure?.message ? `: ${s.failure.message}` : "."
  }`;
  const live = s.state === "queued" || s.state === "running";

  return (
    <section aria-labelledby="scan-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Review</span>
      </nav>

      <PageHeader
        title={live ? "Review in progress" : "Review"}
        titleId="scan-h"
        meta={
          <>
            <Badge tone={runTone[s.state] ?? "neutral"}>{s.state}</Badge>
            {s.partial && s.state !== "partial" && <Badge tone="warn">partial</Badge>}
            {s.started_at && <span>Started {formatDate(s.started_at)}</span>}
            {s.ended_at && <span>· Ended {formatDate(s.ended_at)}</span>}
          </>
        }
        actions={
          <>
            {live && (
              <Button variant="outline" size="sm" disabled={cancel.isPending} onClick={() => setConfirmingScan(scanId)}>
                {cancel.isPending ? "Cancelling..." : "Cancel scan"}
              </Button>
            )}
            {s.report_available && (
              <Button asChild size="sm">
                <Link to={`/projects/${projectId}/reviews/${scanId}`}>
                  <CheckCircle2 size={14} aria-hidden="true" /> Open results
                </Link>
              </Button>
            )}
            {s.state === "failed" && !s.report_available && (
              <Button asChild variant="outline" size="sm">
                <Link to={`/projects/${projectId}/overview#start-h`}>Set up a new review</Link>
              </Button>
            )}
          </>
        }
      />
      <ProjectTabs projectId={projectId} />

      {live && confirmingScan === scanId && (
        <Dialog open onClose={() => setConfirmingScan(null)} labelledBy={cancelHeading} variant="alert">
          <div className="p-5 sm:p-6">
            <h2 id={cancelHeading} className="text-lg font-semibold">Cancel this scan?</h2>
            <p className="mt-2 text-sm text-fg-muted">TraceX will ask the worker to stop this review. The scan stays in the project history.</p>
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <Button type="button" variant="outline" autoFocus onClick={() => setConfirmingScan(null)}>Keep reviewing</Button>
              <Button type="button" variant="danger" onClick={() => { setConfirmingScan(null); cancel.mutate(); }}>Confirm cancellation</Button>
            </div>
          </div>
        </Dialog>
      )}

      <ScanProgress scan={s} live={live} cancellationError={cancel.error} />
      <AgentActivity agents={s.agents} />
      <ToolRuns projectId={projectId} scanId={scanId} live={live} />

      {failureCode && (
        // The stage and the message are what the run said; the code stays as the technical reference it is, instead of
        // being the only thing a reader is given.
        <div className="mt-4 rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
          <p>{failureSentence}</p>
          <p className="mt-1 text-fg-subtle">
            Reference <span className="font-mono">{failureCode}</span>
          </p>
        </div>
      )}
    </section>
  );
}
