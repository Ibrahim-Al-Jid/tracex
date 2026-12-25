// Owner 2, G1 (Phase 1): read one granted repository at one commit into the project.
import { ChevronRight, FolderGit2 } from "lucide-react";
import { Link, useLocation, useParams } from "react-router";
import { ApiError } from "../../../shared/api/errors";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { cn } from "../../../shared/utilities/utils";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useProject } from "../../projects";
import { ProjectTabs } from "../../projects";
import { UploadPanel } from "../archive/UploadPanel";
import { ArtifactLinks } from "../links/ArtifactLinks";
import { ObservationsPanel } from "../observations/ObservationsPanel";
import { PoliciesPanel } from "../policies/PoliciesPanel";
import { NewAssetPanel } from "../assets/NewAssetPanel";
import { CreateContractAsset } from "../contracts/CreateContractAsset";
import { useAssets } from "../assets/hooks";
import { GitHubAccountsPanel } from "../github/GitHubAccountsPanel";
import { GitHubRepositoryForm } from "../github/GitHubRepositoryForm";
import { useGitHubIntake } from "../github/useGitHubIntake";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

/**
 * The six input tabs, in one table rather than a boolean: the tab is the address, and every tab is a link that says
 * which one is current. `/intake` stays the GitHub tab, because existing links and the project tabs' Input entry both
 * point there. Contract sits between the two importers and the three statements because it is the third way content
 * arrives: an OpenAPI document, with the asset it belongs to created as part of storing it.
 */
const INPUT_TABS = [
  { key: "source", label: "Source code", path: "intake/source" },
  { key: "github", label: "GitHub repositories", path: "intake" },
  { key: "contract", label: "Contract", path: "intake/contract" },
  { key: "observations", label: "Observations", path: "intake/observations" },
  { key: "policies", label: "Policies", path: "intake/policies" },
  { key: "links", label: "Artifact links", path: "intake/links" },
] as const;

type InputTab = (typeof INPUT_TABS)[number]["key"];

/** Which tab the address names. A bare `/intake` is GitHub; anything else is the tab whose last segment it ends with. */
function activeTab(pathname: string): InputTab {
  if (pathname.endsWith("/intake")) return "github";
  const found = INPUT_TABS.find((tab) => tab.key !== "github" && pathname.endsWith(`/${tab.key}`));
  return found?.key ?? "source";
}

export function GitHubIntakePage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const { pathname } = useLocation();
  const active = activeTab(pathname);
  const base = `/projects/${projectId}`;

  if (project.isPending) return <LoadingBlock label="Loading the project…" rows={3} className="mt-4" />;
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <ErrorNotice message="This project does not exist or you do not have access." live="status" />;
  }
  if (project.isError) return <ErrorNotice message={describeDisplayError(project.error)} />;

  return (
    <section aria-labelledby="intake-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`${base}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data.name}</Link>
      </nav>
      <PageHeader title="Input" titleId="intake-h" />
      <ProjectTabs projectId={projectId} />
      <nav aria-label="Input types" className="mt-4 flex flex-wrap gap-2">
        {INPUT_TABS.map((tab) => (
          <Link key={tab.path} to={`${base}/${tab.path}`} aria-current={active === tab.key ? "page" : undefined}
            data-testid={`intake-tab-${tab.key}`}
            className={cn("rounded-md px-3 py-2 text-sm font-medium", active === tab.key ? "bg-accent-soft text-fg" : "text-fg-muted hover:bg-surface-hover")}>
            {tab.label}
          </Link>
        ))}
      </nav>
      {active === "github" && <GitHubRepositoryPanel key={projectId} projectId={projectId} />}
      {active === "source" && <SourceCodePanel projectId={projectId} />}
      {active === "contract" && (
        <div className="mt-5 max-w-2xl"><ContractTab key={projectId} projectId={projectId} /></div>
      )}
      {active === "observations" && (
        <div className="mt-5 max-w-2xl"><ObservationsPanel key={projectId} projectId={projectId} /></div>
      )}
      {active === "policies" && (
        <div className="mt-5 max-w-2xl"><PoliciesPanel key={projectId} projectId={projectId} /></div>
      )}
      {active === "links" && (
        <div className="mt-5 max-w-2xl"><ArtifactLinks key={projectId} projectId={projectId} /></div>
      )}
    </section>
  );
}

/**
 * 3-F01: the way in a reader takes to store a contract. The asset is created here, of the kind the document needs, and
 * the flow continues to that new asset's contract address, where the upload lives.
 *
 * It renders `CreateContractAsset` rather than a second form: the upload screen keeps the same component for the one
 * other case it is needed - an address naming an asset that does not exist - and one create-and-navigate path cannot
 * drift from itself.
 */
function ContractTab({ projectId }: { projectId: string }) {
  return (
    <section aria-labelledby="contract-tab-h" className="tx-panel p-5">
      <h2 id="contract-tab-h" className="text-base font-semibold">Store an OpenAPI contract</h2>
      <p className="mt-1 text-sm text-fg-muted">
        The document is stored against an asset of kind openapi, and naming it here creates that asset and opens its
        contract address.
      </p>
      <CreateContractAsset projectId={projectId} />
    </section>
  );
}

function SourceCodePanel({ projectId }: { projectId: string }) {
  const assets = useAssets(projectId);
  const sources = (assets.data?.items ?? []).filter((asset) => asset.kind === "source");
  return (
    <div className="mt-5 max-w-2xl space-y-4">
      <UploadPanel key={projectId} projectId={projectId} />
      <div className="mt-5 max-w-2xl"><NewAssetPanel projectId={projectId} /></div>
      {assets.isSuccess && (sources.length > 0 ? (
        <ul aria-label="Source inputs" className="tx-panel divide-y divide-border">
          {sources.map((asset) => <li key={asset.id} className="break-all px-4 py-3 text-sm">{asset.identifier}</li>)}
        </ul>
      ) : <p className="text-sm text-fg-muted">No assets yet</p>)}
      <Link to={`/projects/${projectId}/overview#start-h`} className="inline-flex text-sm text-accent hover:underline">Go to review</Link>
    </div>
  );
}

function GitHubRepositoryPanel({ projectId }: { projectId: string }) {
  const state = useGitHubIntake(projectId);
  return (
    <section aria-labelledby="github-import-h" className="mt-5">
      <h2 id="github-import-h" className="flex items-center gap-2 text-base font-semibold">
        <FolderGit2 size={20} aria-hidden="true" /> Import from GitHub
      </h2>
      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] xl:items-start">
        <GitHubAccountsPanel projectId={projectId} state={state} />
        <GitHubRepositoryForm projectId={projectId} state={state} />
      </div>
    </section>
  );
}
