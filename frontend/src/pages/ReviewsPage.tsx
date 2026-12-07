// Owner 2, M2: the reviews of one project, in one place, so a review can be found without going through the overview
// or remembering a scan id (REQ-004).
import { ChevronRight, PlayCircle } from "lucide-react";
import { Link, useParams } from "react-router";
import { Button } from "../components/ui/button";
import { EmptyState } from "../components/ui/empty-state";
import { PageHeader } from "../components/ui/page-header";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { useProject } from "../features/projects/hooks";
import { useScans } from "../features/scans/hooks";
import { ReviewTable } from "../features/reviews/ReviewTable";
import { describeError } from "../lib/errors";

export function ReviewsPage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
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
        <EmptyState
          icon={<PlayCircle size={20} />}
          title="No reviews yet"
          line="Upload a codebase on the project overview and start a review; it will be listed here."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
            </Button>
          }
        />
      )}

      {reviews.length > 0 && (
        <div className="mt-5 overflow-x-auto rounded-lg border border-border bg-surface">
          <ReviewTable projectId={projectId} scans={reviews} label="Reviews of this project, newest first" />
        </div>
      )}
    </section>
  );
}
