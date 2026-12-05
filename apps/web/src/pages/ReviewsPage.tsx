// Owner 2, M2: the reviews of one project, in one place, so a review can be found without going through the overview
// or remembering a scan id (REQ-004).
import { ArrowRight, ChevronRight, ListChecks, PlayCircle, ScrollText } from "lucide-react";
import { Link, useParams } from "react-router";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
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
  const scans = useScans(projectId);
  const reviews = scans.data?.items ?? [];

  return (
    <section aria-labelledby="reviews-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Reviews</span>
      </nav>

      <div className="mt-2">
        <h1 id="reviews-h" className="text-2xl font-semibold tracking-tight">Reviews</h1>
        <p className="mt-1 text-xs text-fg-subtle">
          {scans.isSuccess ? `${reviews.length} ${reviews.length === 1 ? "review" : "reviews"} of this project` : "Every review of this project, newest first."}
        </p>
      </div>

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
          <PlayCircle size={22} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">No reviews yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">Upload a codebase on the project overview and start a review; it will be listed here.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      {reviews.length > 0 && (
        <ul className="mt-4 divide-y divide-border rounded-lg border border-border bg-surface">
          {reviews.map((r) => (
            <li key={r.scan_id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <Badge tone={runTone[r.state] ?? "neutral"}>{r.state}</Badge>
              <span className="min-w-0 flex-1">
                <span className="block text-sm text-fg">{r.message}</span>
                <span className="mt-0.5 block font-mono text-[0.6875rem] text-fg-subtle">
                  {r.scan_id}
                  {r.ended_at !== null && ` · ended ${formatDate(r.ended_at)}`}
                </span>
              </span>
              <span className="flex flex-wrap items-center gap-2">
                <Button variant="ghost" size="sm" asChild>
                  <Link to={`/projects/${projectId}/scans/${r.scan_id}`} aria-label={`Open review ${r.scan_id}`}>
                    <ScrollText size={13} aria-hidden="true" /> Open
                  </Link>
                </Button>
                <Button variant="ghost" size="sm" asChild>
                  <Link to={`/projects/${projectId}/findings?review=${encodeURIComponent(r.scan_id)}`} aria-label={`Findings of review ${r.scan_id}`}>
                    <ListChecks size={13} aria-hidden="true" /> Findings
                  </Link>
                </Button>
                {r.state === "completed" && (
                  <Button variant="outline" size="sm" asChild>
                    <Link to={`/projects/${projectId}/scans/${r.scan_id}/report`} aria-label={`Report of review ${r.scan_id}`}>
                      Report <ArrowRight size={13} aria-hidden="true" />
                    </Link>
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
