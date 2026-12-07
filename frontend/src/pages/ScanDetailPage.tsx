// Owner 2, B2: one scan, stage by stage (TRX-05).
import { Ban, CheckCircle2, ChevronRight, CircleDashed, Loader2, MinusCircle, XCircle } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError, type StageState } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { PageHeader } from "../components/ui/page-header";
import { useProject } from "../features/projects/hooks";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { useCancelScan, useScanStatus } from "../features/scans/hooks";
import { formatDuration, stageDurationMs } from "../features/scans/stage-timeline";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";

const runTone: Record<string, BadgeTone> = {
  completed: "ok", partial: "warn", failed: "danger", cancelled: "neutral", running: "info", queued: "neutral",
};

const stageIcon: Record<StageState, typeof CheckCircle2> = {
  queued: CircleDashed, running: Loader2, completed: CheckCircle2, skipped: MinusCircle, failed: XCircle, cancelled: Ban,
};

const stageTone: Record<StageState, string> = {
  queued: "text-fg-subtle", running: "text-info", completed: "text-ok", skipped: "text-fg-subtle", failed: "text-danger", cancelled: "text-fg-subtle",
};

export function ScanDetailPage() {
  const { projectId = "", scanId = "" } = useParams();
  const project = useProject(projectId);
  const q = useScanStatus(projectId, scanId);
  const cancel = useCancelScan(projectId, scanId);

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
    return <p role="alert">This scan does not exist or you do not have access.</p>;
  }
  if (q.isError) return <p role="alert">{describeError(q.error)}</p>;

  const s = q.data;
  const live = s.state === "queued" || s.state === "running";
  const finishedStages = s.stages.filter(({ state }) => state !== "queued" && state !== "running").length;
  // The stage to speak for the review right now: the one running, else the first waiting, else the last to report.
  const current =
    s.stages.find((stage) => stage.state === "running") ??
    s.stages.find((stage) => stage.state === "queued") ??
    [...s.stages].reverse().find((stage) => stage.state !== "skipped");
  // The moment this render speaks for. The status poll replaces the payload every two seconds while the review runs, so
  // a running stage's length moves with the poll and a finished one keeps the length the review recorded.
  const asOf = new Date().toISOString();
  const currentMs = current ? stageDurationMs(current, asOf) : null;

  return (
    <section aria-labelledby="scan-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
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
              <Button variant="outline" size="sm" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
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
          </>
        }
      />
      <ProjectTabs projectId={projectId} />

      <section className="tx-panel mt-5 px-5 py-4" aria-labelledby="scan-progress-h">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="scan-progress-h" className="text-sm font-semibold">Review activity</h2>
          {s.stages.length > 0 && (
            <p className="text-xs text-fg-subtle">{finishedStages} of {s.stages.length} stages resolved</p>
          )}
        </div>
        {s.stages.length > 0 && (
          <div aria-hidden="true" className="mt-3 flex gap-1.5">
            {s.stages.map((stage) => (
              <span key={stage.stage} data-state={stage.state} className="tx-scan-segment h-1.5 flex-1 rounded-full" />
            ))}
          </div>
        )}
        <p role="status" className="mt-3 max-w-prose text-sm text-fg-muted">
          {current ? `${current.label}: ${current.message ?? current.state}${currentMs === null ? "" : ` · ${formatDuration(currentMs)}`}` : s.message}
        </p>
        {cancel.isError && <p role="alert" className="mt-2 text-xs text-danger">{describeError(cancel.error)}</p>}
      </section>

      <details className="tx-panel mt-4" open={!live}>
        <summary className="cursor-pointer px-5 py-3 text-sm font-medium text-fg">
          Stage history ({s.stages.length})
        </summary>
        <ol className="divide-y divide-border border-t border-border">
          {s.stages.map((stage) => {
            const Icon = stageIcon[stage.state] ?? CircleDashed;
            return (
              <li key={stage.stage} className="flex gap-3 px-5 py-3">
                <Icon size={16} aria-hidden="true" className={`mt-0.5 shrink-0 ${stageTone[stage.state] ?? ""} ${stage.state === "running" ? "animate-spin" : ""}`} />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium">{stage.label}</span>
                    <span className="font-mono text-xs text-fg-subtle">{stage.stage}</span>
                    <span className="ml-auto text-xs text-fg-muted">
                      {stage.state}
                      {(() => {
                        const ms = stageDurationMs(stage, asOf);
                        return ms === null ? null : <span className="ml-2 font-mono text-fg-subtle">{formatDuration(ms)}</span>;
                      })()}
                    </span>
                  </div>
                  {stage.message && <p className="mt-1 text-xs text-fg-muted">{stage.message}</p>}
                  {stage.reason_code && <p className="mt-1 font-mono text-xs text-fg-subtle">reason: {stage.reason_code}</p>}
                </div>
              </li>
            );
          })}
        </ol>
      </details>

      {s.agents.length > 0 && (
        <section aria-labelledby="agents-h" className="mt-6">
          <h2 id="agents-h" className="text-sm font-semibold">Specialists</h2>
          <p className="mt-1 text-xs text-fg-subtle">The runs behind the analysis stage, with the state each one finished in.</p>
          <ul className="mt-3 grid gap-2">
            {s.agents.map((agent) => (
              <li key={agent.agent_id} className="rounded-lg border border-border bg-surface px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium">{agent.name}</span>
                  <span className="font-mono text-xs text-fg-subtle">{agent.agent_id}</span>
                  <Badge tone={runTone[agent.state] ?? "neutral"} className="ml-auto">{agent.state}</Badge>
                </div>
                {agent.message && <p className="mt-1 text-xs text-fg-muted">{agent.message}</p>}
                {agent.reason_code && <p className="mt-1 font-mono text-xs text-fg-subtle">reason: {agent.reason_code}</p>}
                {agent.model_calls > 0 && (
                  <p className="mt-1 text-xs text-fg-subtle">
                    {agent.model_calls} model call{agent.model_calls === 1 ? "" : "s"} · {agent.tokens.toLocaleString()} tokens
                  </p>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {s.failure?.reason_code && (
        <p className="mt-4 rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
          Failed at a stage with reason <span className="font-mono">{s.failure.reason_code}</span>.
        </p>
      )}
    </section>
  );
}
