// Owner 2, M2: the reviews of one project, in one place, so a review can be found without going through the overview
// or remembering a scan id (REQ-004).
import { ChevronRight, PlayCircle } from "lucide-react";
import { Link, useNavigate, useParams } from "react-router";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { PageHeader } from "../components/ui/page-header";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { useProject } from "../features/projects/hooks";
import { useScans } from "../features/scans/hooks";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";

const runTone: Record<string, BadgeTone> = {
  completed: "ok",
  partial: "warn",
  failed: "danger",
  cancelled: "neutral",
  running: "info",
  queued: "neutral",
};

export function ReviewsPage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const navigate = useNavigate();
  const scans = useScans(projectId);
  const reviews = scans.data?.items ?? [];

  return (
    <section aria-labelledby="reviews-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Reviews</span>
      </nav>

      <PageHeader
        title="Reviews"
        titleId="reviews-h"
        meta={
          scans.isSuccess
            ? `${reviews.length} ${reviews.length === 1 ? "review" : "reviews"} of this project`
            : "Review history for this project."
        }
        actions={
          reviews.length > 0 && (
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/overview`}><PlayCircle size={14} aria-hidden="true" /> Start a review</Link>
            </Button>
          )
        }
      />

      <ProjectTabs projectId={projectId} />

      {scans.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading reviews…</p>}

      {scans.isError && (
        <div role="alert" className="mt-4 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(scans.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void scans.refetch()}>Try again</Button>
        </div>
      )}

      {scans.isSuccess && reviews.length === 0 && (
        <div className="mt-4 rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
          <PlayCircle size={20} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">No reviews yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">Upload a codebase on the project overview and start a review; it will be listed here.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      {reviews.length > 0 && (
        <div className="mt-5 overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="tx-data-table w-full text-left text-sm">
            <caption className="sr-only">Reviews of this project, newest first</caption>
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">State</th>
                <th scope="col">Review</th>
                <th scope="col"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {reviews.map((r) => {
                const finished = r.state === "completed" || r.state === "partial";
                // A finished review opens its results; one that is still going or stopped opens its own screen.
                const opens = finished
                  ? `/projects/${projectId}/reviews/${r.scan_id}`
                  : `/projects/${projectId}/scans/${r.scan_id}`;
                return (
                  <tr key={r.scan_id} className="cursor-pointer border-t border-border hover:bg-surface-2" onClick={() => navigate(opens)}>
                    <td className="whitespace-nowrap px-4 py-3 text-fg-muted">
                      {r.ended_at !== null ? formatDate(r.ended_at) : "Not finished"}
                    </td>
                    <td className="px-4 py-3"><Badge tone={runTone[r.state] ?? "neutral"}>{r.state}</Badge></td>
                    <td className="px-4 py-3 text-fg">{r.message}</td>
                    <td className="whitespace-nowrap px-4 py-3 text-right">
                      {/* The row opens on a click; these are the controls a keyboard reaches, so they stop the row's own
                          handler from firing a second navigation. */}
                      <span className="inline-flex items-center gap-3" onClick={(event) => event.stopPropagation()}>
                        <Link to={`/projects/${projectId}/scans/${r.scan_id}`} aria-label={`Open review ${r.scan_id}`} className="text-fg-muted hover:text-fg">
                          Open
                        </Link>
                        {finished && (
                          <Link to={opens} aria-label={`Results of review ${r.scan_id}`} className="text-accent hover:underline">
                            Results
                          </Link>
                        )}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
