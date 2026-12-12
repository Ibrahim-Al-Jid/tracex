import "./progress.css";
import { Ban, CheckCircle2, CircleDashed, Loader2, MinusCircle, XCircle } from "lucide-react";
import { describeDisplayError } from "../../../shared/utilities/errors";
import type { ScanStatus, StageState } from "./api";
import { formatDuration, stageDurationMs } from "./stage-timeline";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const stageIcon: Record<StageState, typeof CheckCircle2> = {
  queued: CircleDashed, running: Loader2, completed: CheckCircle2, skipped: MinusCircle, failed: XCircle, cancelled: Ban,
};

const stageTone: Record<StageState, string> = {
  queued: "text-fg-subtle", running: "text-info", completed: "text-ok", skipped: "text-fg-subtle", failed: "text-danger", cancelled: "text-fg-subtle",
};

export function ScanProgress({ scan: s, live, cancellationError }: { scan: ScanStatus; live: boolean; cancellationError: Error | null }) {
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
    <>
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
        {cancellationError !== null && <ErrorNotice className="mt-2 text-xs" message={describeDisplayError(cancellationError)} />}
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
    </>
  );
}
