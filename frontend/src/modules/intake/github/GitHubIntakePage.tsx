// Owner 2, G1 (Phase 1): read one granted repository at one commit into the project (docs/foundation/github-intake.md).
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { ChevronRight, FolderGit2, GitBranch, Lock, PlayCircle, ShieldCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, type FormEvent } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { ApiError } from "../../../shared/api/client";
import { Badge } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { Label } from "../../../shared/ui/forms/label";
import { PageHeader } from "../../../shared/components/page-header";
import {
  isAccessRevoked,
  githubErrorMessage,
  githubKeys,
  useAvailableGitHubInstallations,
  useGitHubInstallations,
  useGitHubRefs,
  useGitHubRepositories,
  useResolvedGitHubRef,
  useImportRepository,
} from "./hooks";
import { useSession } from "../../authentication/session";
import { useProject } from "../../projects/hooks";
import { ProjectTabs } from "../../projects/ProjectTabs";
import { UploadPanel } from "../archive/UploadPanel";
import { useAssets } from "../archive/hooks";
import { cn } from "../../../shared/utilities/utils";
import { formatDate } from "../../../shared/utilities/date";
import { describeError } from "../../../shared/utilities/errors";

const selectClass =
  "block h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50";

export function GitHubIntakePage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const { pathname } = useLocation();
  const github = pathname.endsWith("/intake");
  const base = `/projects/${projectId}`;

  if (project.isPending) return <LoadingBlock label="Loading the project…" rows={3} className="mt-4" />;
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <p role="alert">This project does not exist or you do not have access.</p>;
  }
  if (project.isError) return <p role="alert">{describeError(project.error)}</p>;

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
        {[{ label: "Source code", path: "input", active: !github },
          { label: "GitHub repositories", path: "intake", active: github }].map((tab) => (
          <Link key={tab.path} to={`${base}/${tab.path}`} aria-current={tab.active ? "page" : undefined}
            className={cn("rounded-md px-3 py-2 text-sm font-medium", tab.active ? "bg-accent-soft text-fg" : "text-fg-muted hover:bg-surface-hover")}>
            {tab.label}
          </Link>
        ))}
      </nav>
      {github ? <GitHubRepositoryPanel projectId={projectId} /> : <SourceCodePanel projectId={projectId} />}
    </section>
  );
}

function SourceCodePanel({ projectId }: { projectId: string }) {
  const assets = useAssets(projectId);
  const sources = (assets.data?.items ?? []).filter((asset) => asset.kind === "source");
  return (
    <div className="mt-5 max-w-2xl space-y-4">
      <UploadPanel projectId={projectId} />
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
  const qc = useQueryClient();
  const { account_id } = useSession();
  const available = useAvailableGitHubInstallations();
  const installations = useGitHubInstallations();
  const [params] = useSearchParams();
  const returnedConnection = params.get("github_connection");
  const returnError = params.get("github_error");
  const [connectionId, setConnectionId] = useState<string | null>(returnedConnection);
  const [repository, setRepository] = useState("");
  const [ref, setRef] = useState("");
  const [revokedNotice, setRevokedNotice] = useState<string | null>(null);

  const repositorySelectId = useId();
  const refId = useId();

  const connected = installations.data?.items ?? [];
  const active = connected.filter((i) => i.state === "active");
  const accounts = available.data?.items ?? [];
  const loginFor = (installationId: string) =>
    accounts.find((a) => a.installation_id === installationId)?.account_login ?? null;
  const nameFor = (installationId: string) => loginFor(installationId) ?? `Installation ${installationId}`;
  const chosen = active.find((i) => i.id === connectionId) ?? null;
  const repositoryList = useGitHubRepositories(chosen?.id ?? null);
  const importRepository = useImportRepository(projectId);
  const selectedRepository = repositoryList.data?.items.find((r) => r.full_name === repository) ?? null;
  // The branches and tags the repository offers, and the commit the chosen one names right now. Reading the commit is
  // what lets the screen name an immutable snapshot before anything is imported.
  const refs = useGitHubRefs(chosen?.id ?? null, selectedRepository?.full_name ?? null);
  const resolved = useResolvedGitHubRef(chosen?.id ?? null, selectedRepository?.full_name ?? null, ref === "" ? null : ref);

  // The first active installation is the one an owner almost always means; a single one needs no choice at all.
  // A choice that is no longer active (revoked since) falls back to the first one that still is.
  useEffect(() => {
    if (chosen === null && active.length > 0) setConnectionId(active[0]?.id ?? null);
  }, [chosen, active]);

  // GitHub withdrew access: the server marked the installation revoked, so read the list again and keep the reason.
  const listError = repositoryList.error;
  useEffect(() => {
    if (isAccessRevoked(listError)) {
      setRevokedNotice(describeError(listError));
      void qc.invalidateQueries({ queryKey: githubKeys.installations(account_id) });
    }
  }, [listError, qc, account_id]);
  const repositoryProblem = repositoryList.isError ? describeError(repositoryList.error) : revokedNotice;

  async function submitImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (chosen === null || selectedRepository === null) return;
    try {
      await importRepository.mutateAsync({
        github_connection_id: chosen.id,
        repository: selectedRepository.full_name,
        ref: ref.trim() === "" ? null : ref.trim(),
      });
    } catch {
      /* the mutation error is rendered below */
    }
  }

  return (
    <section aria-labelledby="github-import-h" className="mt-5">
      <h2 id="github-import-h" className="flex items-center gap-2 text-base font-semibold">
        <FolderGit2 size={20} aria-hidden="true" /> Import from GitHub
      </h2>
      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] xl:items-start">
        <section aria-labelledby="accounts-h" className="tx-panel">
          <h2 id="accounts-h" className="flex items-center gap-2 border-b border-border px-4 py-3 text-sm font-semibold">
            <ShieldCheck size={16} aria-hidden="true" className="text-accent" /> GitHub accounts
          </h2>

          <div className="space-y-2 px-4 py-3">
            <Button asChild size="sm">
              <a href={`/v1/github/install/start?project_id=${encodeURIComponent(projectId)}`}>Connect GitHub</a>
            </Button>
            {returnError && <p role="alert" className="text-sm text-danger">{githubErrorMessage(returnError)}</p>}
            {returnedConnection !== null && returnError === null && chosen !== null && (
              <p role="status" className="text-sm text-ok">GitHub is connected. Choose a repository to import.</p>
            )}
          </div>
          {available.isPending && <LoadingBlock label="Loading the GitHub accounts…" rows={3} className="px-4 py-3" />}
          {available.isError && !returnError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(available.error)}</p>}
          {available.isSuccess && accounts.length === 0 && active.length === 0 && (
            <p className="px-4 py-4 text-sm text-fg-muted">No GitHub account has given TraceX access yet.</p>
          )}
          {active.length > 0 && (
            <ul className="divide-y divide-border border-t border-border">
              {active.map((installation) => (
                <li key={installation.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <span className="text-sm font-medium">{nameFor(installation.installation_id)}</span>
                  <Badge tone="ok">connected</Badge>
                  <span className="ml-auto text-xs text-fg-subtle">Connected {formatDate(installation.created_at)}</span>
                </li>
              ))}
            </ul>
          )}

          {/* A connection GitHub withdrew is still listed, because a review that pointed at it has to say why it cannot read. */}
          {connected.some((i) => i.state !== "active") && (
            <ul className="divide-y divide-border border-t border-border">
              {connected.filter((i) => i.state !== "active").map((i) => (
                <li key={i.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <span className="text-sm">{nameFor(i.installation_id)}</span>
                  <Badge tone="warn">{i.state}</Badge>
                  <span className="ml-auto text-xs text-fg-subtle">Grant access on GitHub again to read from this account.</span>
                </li>
              ))}
            </ul>
          )}

        </section>

        <section aria-labelledby="import-h" className="tx-panel p-4">
          <h2 id="import-h" className="flex items-center gap-2 text-sm font-semibold">
            <GitBranch size={16} aria-hidden="true" className="text-accent" /> Repository and commit
          </h2>
          <p className="mt-1 text-xs text-fg-muted">Pick a repository the installation can read, and the commit to import. The default branch is used when you name none.</p>

          {active.length === 0 && (
            <p className="mt-2 text-xs text-fg-subtle">Connect a GitHub account to choose a repository.</p>
          )}

          <form className="mt-3 space-y-3" noValidate onSubmit={(e) => void submitImport(e)}>
            {active.length > 1 && (
              <div className="max-w-md">
                <Label htmlFor="intake-installation">GitHub account</Label>
                <select
                  id="intake-installation"
                  className={selectClass}
                  value={connectionId ?? ""}
                  onChange={(e) => { setConnectionId(e.target.value); setRepository(""); setRef(""); setRevokedNotice(null); }}
                >
                  {active.map((i) => (
                    <option key={i.id} value={i.id}>{nameFor(i.installation_id)}</option>
                  ))}
                </select>
              </div>
            )}

            <div className="max-w-md">
              <Label htmlFor={repositorySelectId}>Repository</Label>
              <select
                id={repositorySelectId}
                className={selectClass}
                value={repository}
                onChange={(e) => { setRepository(e.target.value); setRef(""); }}
                disabled={chosen === null || repositoryList.isPending}
              >
                {/* A query with nothing to ask about never leaves pending, so the label says which thing is missing. */}
                <option value="">
                  {chosen === null
                    ? "Connect a GitHub account first"
                    : repositoryList.isPending
                      ? "Loading repositories…"
                      : "Choose a repository"}
                </option>
                {(repositoryList.data?.items ?? []).map((r) => (
                  <option key={r.repository_id} value={r.full_name}>
                    {r.full_name}{r.private ? " (private)" : ""}
                  </option>
                ))}
              </select>
              {chosen !== null && repositoryList.isSuccess && repositoryList.data.items.length === 0 && (
                <p className="mt-1 text-xs text-fg-subtle">This installation can read no repositories. Grant it access on GitHub, then reconnect.</p>
              )}
              {repositoryProblem !== null && <p role="alert" className="mt-1 text-xs text-danger">{repositoryProblem}</p>}
            </div>

            <div className="max-w-md">
              <Label htmlFor={refId}>Branch or tag</Label>
              <select
                id={refId}
                className={selectClass}
                value={ref}
                onChange={(e) => setRef(e.target.value)}
                disabled={importRepository.isPending || selectedRepository === null || refs.isPending}
                aria-describedby={`${refId}-hint`}
              >
                <option value="">
                  {selectedRepository === null ? "Choose a repository first" : `Default branch (${selectedRepository.default_branch})`}
                </option>
                {(refs.data?.branches ?? []).map((b) => (
                  <option key={`branch-${b}`} value={b}>{b}</option>
                ))}
                {(refs.data?.tags ?? []).map((t) => (
                  <option key={`tag-${t}`} value={`refs/tags/${t}`}>tag {t}</option>
                ))}
              </select>
              <p id={`${refId}-hint`} className="mt-1 text-xs text-fg-subtle">The branch or tag to read. The commit it names is resolved before anything is imported.</p>
              {refs.isError && <p role="alert" className="mt-1 text-xs text-danger">{describeError(refs.error)}</p>}
              {selectedRepository !== null && resolved.isPending && (
                <p role="status" className="mt-1 text-xs text-fg-muted">Resolving the commit…</p>
              )}
              {resolved.isError && <p role="alert" className="mt-1 text-xs text-danger">{describeError(resolved.error)}</p>}
              {resolved.isSuccess && (
                // The date is the committer date GitHub reports; a payload without one says the commit and nothing else.
                <p className="mt-1 text-xs text-fg-muted">
                  Will read commit <span className="font-mono">{resolved.data.commit.slice(0, 12)}</span>
                  {resolved.data.committed_at !== null && ` · committed ${formatDate(resolved.data.committed_at)}`}
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" disabled={importRepository.isPending || chosen === null || selectedRepository === null || !resolved.isSuccess}>
                <PlayCircle size={14} aria-hidden="true" /> {importRepository.isPending ? "Importing…" : "Import repository"}
              </Button>
              {selectedRepository?.private && (
                <span className="flex items-center gap-1 text-xs text-fg-subtle"><Lock size={14} aria-hidden="true" /> Private repository</span>
              )}
            </div>
          </form>

          {importRepository.isPending && <p role="status" className="mt-3 text-xs text-fg-muted">Reading {selectedRepository?.full_name} from GitHub…</p>}
          {importRepository.isError && <p role="alert" className="mt-3 text-xs text-danger">{describeError(importRepository.error)}</p>}
          {importRepository.isSuccess && (
            <div role="status" className="mt-3 rounded-md border border-ok/40 bg-ok-soft px-3 py-2 text-xs text-ok">
              <p>
                Imported {importRepository.data.repository} at <span className="font-mono">{importRepository.data.commit.slice(0, 12)}</span> from {importRepository.data.ref}.
                {importRepository.data.reused ? " The same files were already stored, so they were reused." : ""}
              </p>
              <p className="mt-1">
                <Link to={`/projects/${projectId}/overview`} className="underline underline-offset-2">Start a scan on the imported snapshot</Link>
              </p>
            </div>
          )}
        </section>
      </div>
    </section>
  );
}
