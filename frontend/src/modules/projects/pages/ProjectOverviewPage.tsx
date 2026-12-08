import { ChevronRight, FileArchive, FolderKanban, PlayCircle } from "lucide-react";
import { Link, useLocation, useParams } from "react-router";
import { Workspace } from "../../../app/layouts/Workspace";
import { ApiError } from "../../../shared/api/errors";
import { Badge } from "../../../shared/ui/data-display/badge";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { Button } from "../../../shared/ui/forms/button";
import { formatDate } from "../../../shared/utilities/date";
import { describeError } from "../../../shared/utilities/errors";
import { useScans } from "../../assessments/execution/hooks";
import { useSession } from "../../authentication/session";
import { useArtifacts } from "../../intake/archive/hooks";
import { useAssets } from "../../intake/assets/hooks";
import { LatestProjectReview } from "../components/LatestProjectReview";
import { latestSources, ProjectSourceSummary } from "../components/ProjectSourceSummary";
import { StartProjectReview } from "../components/StartProjectReview";
import { useProject } from "../hooks";
import { ProjectLifecycle } from "../ProjectLifecycle";
import { ProjectTabs } from "../ProjectTabs";
import { refusalFor, restoreWindowFor } from "../restore-window";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function ProjectOverviewPage() {
  const { projectId = "" } = useParams();
  return <ProjectOverview key={projectId} projectId={projectId} />;
}

function ProjectOverview({ projectId }: { projectId: string }) {
  const { search } = useLocation();
  const { account_id } = useSession();
  const project = useProject(projectId);
  const artifacts = useArtifacts(projectId);
  const scans = useScans(projectId);
  const assets = useAssets(projectId);
  // A deleted project stops being readable, so the restore window is what the delete noted, not something this page can
  // read back: the 404 below is what says the project is in its window.
  const deletion = restoreWindowFor(account_id, projectId);
  // A restore that was refused has no window left to read, but the refusal is what this screen has to say, so it keeps
  // the reader here instead of dropping them on the 404 below.
  const refusal = refusalFor(account_id, projectId);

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
    return <ErrorNotice message="This project does not exist or you do not have access." live="status" />;
  }
  if (project.isError) return <ErrorNotice message={describeError(project.error)} />;

  const p = project.data;
  const uploads = artifacts.data?.items ?? [];
  const declaredAssets = assets.data?.items ?? [];
  const sources = latestSources(uploads);
  const sourceStatus = artifacts.isError ? "Sources unavailable"
    : artifacts.isSuccess ? (sources.size > 0 ? "Source ready" : "Source needed") : null;
  return (
    <section aria-labelledby="overview-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">{p.name}</span>
      </nav>

      <header className="tx-panel mt-3 flex flex-wrap items-center gap-4 bg-linear-to-br from-accent-soft to-surface p-4 sm:p-6">
        <span className="tx-icon-tile size-11 shrink-0"><FolderKanban size={20} aria-hidden="true" /></span>
        <div className="min-w-0 flex-1 basis-40">
          <h1 id="overview-h" className="tx-page-title">{p.name}</h1>
          <div className="tx-page-meta mt-2">
            <span>Created {formatDate(p.created_at)}</span>
            {p.state !== "active" && <Badge tone="warn">{p.state}</Badge>}
            {sourceStatus && <Badge tone={sources.size > 0 && !artifacts.isError ? "ok" : "neutral"}>{sourceStatus}</Badge>}
          </div>
        </div>
        <div className="flex w-full flex-wrap gap-2 sm:w-auto">
          {p.state === "active" && (
            <Button variant={sources.size > 0 ? "outline" : "default"} asChild>
              <Link to={{ pathname: `/projects/${projectId}/input`, search }}>
                <FileArchive size={16} aria-hidden="true" /> Add source
              </Link>
            </Button>
          )}
          {p.state === "active" && sources.size > 0 && (
            <Button asChild>
              <Link to={{ search, hash: "#start-h" }}>
                <PlayCircle size={16} aria-hidden="true" /> Configure review
              </Link>
            </Button>
          )}
        </div>
      </header>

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
