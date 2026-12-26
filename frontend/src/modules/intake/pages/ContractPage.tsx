// Owner 2, E1.2: the contract screen of one asset. The address names the asset, because a contract belongs to one, and
// the panel below is the whole flow; this page only puts it under the project's shell so the way back is where every
// other project screen keeps it.
import { ChevronRight } from "lucide-react";
import { Link, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ProjectTabs, useProject } from "../../projects";
import { ContractUploadPanel } from "../contracts/ContractUploadPanel";

export function ContractPage() {
  const { projectId = "", assetId = "" } = useParams();
  const project = useProject(projectId);

  if (project.isPending) return <LoadingBlock label="Loading the project…" rows={3} className="mt-4" />;
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <ErrorNotice message="This project does not exist or you do not have access." live="status" />;
  }
  if (project.isError) return <ErrorNotice message={describeDisplayError(project.error)} />;

  return (
    <section aria-labelledby="contract-page-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data.name}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">API contract</span>
      </nav>
      <PageHeader title="API contract" titleId="contract-page-h" />
      <ProjectTabs projectId={projectId} />
      <div className="mt-5 max-w-2xl">
        <ContractUploadPanel key={`${projectId}:${assetId}`} projectId={projectId} assetId={assetId} />
      </div>
    </section>
  );
}
