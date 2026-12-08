import { ChevronRight } from "lucide-react";
import { Link, useParams } from "react-router";
import { Workspace } from "../../../app/layouts/Workspace";
import { ApiError } from "../../../shared/api/errors";
import { PageHeader } from "../../../shared/components/page-header";
import { Badge } from "../../../shared/ui/data-display/badge";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { formatDate } from "../../../shared/utilities/date";
import { describeError } from "../../../shared/utilities/errors";
import { useScans } from "../../assessments/execution/hooks";
import { useArtifacts } from "../../intake/archive/hooks";
import { useAssets } from "../../intake/assets/hooks";
import { LatestProjectReview } from "../components/LatestProjectReview";
import { latestSources, ProjectSourceSummary } from "../components/ProjectSourceSummary";
import { StartProjectReview } from "../components/StartProjectReview";
import { useProject } from "../hooks";
import { ProjectLifecycle } from "../ProjectLifecycle";
import { ProjectTabs } from "../ProjectTabs";
import { refusalFor, restoreWindowFor } from "../restore-window";

export function ProjectOverviewPage() {
  const { projectId = "" } = useParams();
  return <ProjectOverview key={projectId} projectId={projectId} />;
}

function ProjectOverview({ projectId }: { projectId: string }) {
  const project = useProject(projectId);
  const artifacts = useArtifacts(projectId);
  const scans = useScans(projectId);
  const assets = useAssets(projectId);
  // A deleted project stops being readable, so the restore window is what the delete noted, not something this page can
  // read back: the 404 below is what says the project is in its window.
  const deletion = restoreWindowFor(projectId);
  // A restore that was refused has no window left to read, but the refusal is what this screen has to say, so it keeps
  // the reader here instead of dropping them on the 404 below.
  const refusal = refusalFor(projectId);

  if (project.isPending) return <LoadingBlock label="Loading the project…" rows={3} className="mt-4" />;
  // Only a delete made in this tab opens this screen: a project that was never readable is not one being deleted.
  if (project.error instanceof ApiError && project.error.status === 404 && (deletion !== null || refusal !== null)) {
    const name = deletion === null || deletion.name === "" ? "This project" : deletion.name;
    return (
      <section aria-labelledby="overview-h">
        <h1 id="overview-h" className="text-2xl font-semibold tracking-tight">{name}</h1>
        <p className="mt-1 text-xs text-fg-subtle">Nothing under it is readable while it is deleted. Restoring it, while the window is open, brings it all back.</p>
        <div className="mt-6">
          <ProjectLifecycle projectId={projectId} state="deleting" name={name} refusal={refusal} />
        </div>
      </section>
    );
  }
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <p role="alert">This project does not exist or you do not have access.</p>;
  }
  if (project.isError) return <p role="alert">{describeError(project.error)}</p>;

  const p = project.data;
  const uploads = artifacts.data?.items ?? [];
  const declaredAssets = assets.data?.items ?? [];
  const sources = latestSources(uploads);
  return (
    <section aria-labelledby="overview-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">{p.name}</span>
      </nav>

      <PageHeader
        title={p.name}
        titleId="overview-h"
        meta={
          <>
            {/* An active project is the normal case, so it says nothing; a project on its way out has to say so. */}
            {p.state !== "active" && <Badge tone="warn">{p.state}</Badge>}
            <span>Created {formatDate(p.created_at)}</span>
          </>
        }
      />

      <ProjectTabs projectId={projectId} />

      <Workspace rail={
        <>
          <LatestProjectReview projectId={projectId} scans={scans} />
          <ProjectSourceSummary sources={sources} artifacts={uploads} assets={declaredAssets} />
        </>
      }>
        <StartProjectReview projectId={projectId} artifacts={artifacts} assets={declaredAssets} sources={sources} />
      </Workspace>
    </section>
  );
}
