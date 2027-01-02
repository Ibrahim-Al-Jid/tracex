// Owner 2, M2: the reviews of one project, in one place, so a review can be found without going through the overview
// or remembering a scan id (REQ-004).
import { ChevronRight, PlayCircle } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { Select } from "../../../shared/ui/forms/select";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { ProjectTabs } from "../../projects";
import { useProject } from "../../projects";
import { useScans } from "../execution/hooks";
import { ReviewTable } from "../history/ReviewTable";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function ReviewsPage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const scans = useScans(projectId);
  const all = scans.data?.items ?? [];
  // The states a review can be in, in the order a reader looks for them. Filtering here is over the rows the page holds,
  // which is what the API's list answers; the count below says how many were read.
  const [state, setState] = useState("");
  const states = useMemo(
    () => ["completed", "partial", "failed", "cancelled", "running", "queued"].filter((value) => all.some((scan) => scan.state === value)),
    [all],
  );
  const reviews = state === "" ? all : all.filter((scan) => scan.state === state);

  return (
    <section aria-labelledby="reviews-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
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
            ? `${reviews.length} of ${all.length} ${all.length === 1 ? "review" : "reviews"} of this project`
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
        <ErrorNotice variant="banner" className="mt-4" message={describeDisplayError(scans.error)} onRetry={() => void scans.refetch()} />
      )}

      {scans.isSuccess && all.length > 0 && (
        <div className="mt-4 flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="reviews-state" className="mb-1 block text-xs text-fg-muted">State</label>
            <Select id="reviews-state" value={state} onChange={(event) => setState(event.target.value)} className="w-48">
              <option value="">Every state ({all.length})</option>
              {states.map((value) => <option key={value} value={value}>{value} ({all.filter((scan) => scan.state === value).length})</option>)}
            </Select>
          </div>
          {scans.data?.truncated === true && (
            <p className="text-xs text-fg-muted">The newest {all.length} reviews were read; older ones are not listed here.</p>
          )}
        </div>
      )}

      {scans.isSuccess && reviews.length === 0 && state !== "" && (
        <p className="tx-panel mt-4 p-4 text-sm text-fg-muted">No review of this project is in that state.</p>
      )}

      {scans.isSuccess && all.length === 0 && (
        <EmptyState
          icon={<PlayCircle size={20} />}
          title="No reviews yet"
          line="Add a codebase in Input, then start a review from the project overview."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
            </Button>
          }
        />
      )}

      {reviews.length > 0 && (
        <div className="mt-5 overflow-x-auto tx-panel">
          <ReviewTable projectId={projectId} scans={reviews} label="Reviews of this project, newest first" />
        </div>
      )}
    </section>
  );
}
