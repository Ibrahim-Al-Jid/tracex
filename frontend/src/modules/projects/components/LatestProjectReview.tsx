import { ChevronRight, PlayCircle } from "lucide-react";
import { Link } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { formatDate } from "../../../shared/utilities/date";
import { describeError } from "../../../shared/utilities/errors";
import type { ScanState } from "../../assessments/execution/api";
import type { useScans } from "../../assessments/execution/hooks";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const labels: Record<ScanState, string> = {
  queued: "Queued", running: "Running", completed: "Finished", partial: "Partial", failed: "Failed", cancelled: "Cancelled",
};

export function LatestProjectReview({ projectId, scans }: { projectId: string; scans: ReturnType<typeof useScans> }) {
  const latest = scans.data?.items[0] ?? null;
  const live = latest !== null && (latest.state === "running" || latest.state === "queued");
  return (
    <section aria-labelledby="reviews-h" className="tx-panel">
      <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h2 id="reviews-h" className="text-sm font-semibold">Latest review</h2>
        {/* The one fact worth having before the reader scrolls: the accent means still moving, a green dot means done. */}
        {latest !== null && (
          <span className={live
            ? "inline-flex items-center gap-1.5 rounded-full bg-accent px-2 py-0.5 text-xs font-semibold text-accent-fg"
            : "inline-flex items-center gap-1.5 rounded-full bg-surface-raised px-2 py-0.5 text-xs font-medium text-fg-muted"}>
            <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${live ? "bg-accent-fg" : "bg-ok"}`} />
            {labels[latest.state] ?? latest.state}
          </span>
        )}
      </div>
      {scans.isPending && <LoadingBlock label="Loading the reviews…" rows={2} className="px-4 py-3" />}
      {scans.isError && <ErrorNotice className="px-4 py-3 text-sm" message={describeError(scans.error)} />}
      {scans.isSuccess && latest === null && (
        <EmptyState
          icon={<PlayCircle size={20} />}
          title="No reviews yet"
          line="Start a review from this page; the latest one is named here, and the rest are under Reviews."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to="#start-h">Start a review</Link>
            </Button>
          }
        />
      )}
      {latest !== null && (
        <div className="space-y-2 px-4 py-3">
          {latest.ended_at !== null && <p className="text-xs text-fg-subtle">Finished {formatDate(latest.ended_at)}</p>}
          {latest.message !== "" && <p className="text-sm text-fg-muted">{latest.message}</p>}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            <Link
              to={`/projects/${projectId}/scans/${latest.scan_id}`}
              className="inline-flex items-center gap-1 font-medium text-fg hover:underline"
            >
              Open the review <ChevronRight size={14} aria-hidden="true" />
            </Link>
            {(scans.data?.items.length ?? 0) > 1 && (
              <Link to={`/projects/${projectId}/reviews`} className="text-fg-muted hover:text-fg">
                All {scans.data?.items.length} reviews
              </Link>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
