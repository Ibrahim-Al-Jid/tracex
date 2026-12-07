// Owner 2, G1 (Phase 1): read one granted repository at one commit into the project (docs/foundation/github-intake.md).
import { LoadingBlock } from "../components/ui/loading-block";
import { ChevronRight, FolderGit2, GitBranch, Lock, PlayCircle, ShieldCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { PageHeader } from "../components/ui/page-header";
import {
  isAccessRevoked,
  githubKeys,
  useAvailableGitHubInstallations,
  useGitHubInstallations,
  useGitHubRefs,
  useGitHubRepositories,
  useResolvedGitHubRef,
  useImportRepository,
  useRegisterGitHubInstallation,
} from "../features/github/hooks";
import { useSession } from "../features/auth/session";
import { useProject } from "../features/projects/hooks";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";

const selectClass =
  "block h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50";

/** One repository, read through a read-only installation. Nothing is cloned and nothing is written back. */
export function GitHubIntakePage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const qc = useQueryClient();
  const { account_id } = useSession();
  const available = useAvailableGitHubInstallations();
  const installations = useGitHubInstallations();
  const register = useRegisterGitHubInstallation();
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [repository, setRepository] = useState("");
  const [ref, setRef] = useState("");
  const [installationId, setInstallationId] = useState("");
  const [installationError, setInstallationError] = useState<string | null>(null);
  const [revokedNotice, setRevokedNotice] = useState<string | null>(null);

  const repositorySelectId = useId();
  const refId = useId();
  const installationInputId = useId();
  const installationHintId = `${installationInputId}-hint`;

  const connected = installations.data?.items ?? [];
  const active = connected.filter((i) => i.state === "active");
  const accounts = available.data?.items ?? [];
  // A login is what a person recognises; the numeric installation id stays for the troubleshooting note below.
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

  async function connect(id: string) {
    try {
      await register.mutateAsync(id);
    } catch {
      /* the mutation error is rendered above the list */
    }
  }

  async function submitInstallation(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = installationId.trim();
    if (!/^[0-9]{1,20}$/.test(value)) {
      setInstallationError("Use the numeric installation id GitHub shows for the App.");
      return;
    }
    setInstallationError(null);
    try {
      await register.mutateAsync(value);
      setInstallationId("");
    } catch {
      /* the mutation error is rendered below */
    }
  }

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

  if (project.isPending) return <LoadingBlock label="Loading the project…" rows={3} className="mt-4" />;
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <p role="alert">This project does not exist or you do not have access.</p>;
  }
  if (project.isError) return <p role="alert">{describeError(project.error)}</p>;

  return (
    <section aria-labelledby="intake-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data.name}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Import from GitHub</span>
      </nav>

      <PageHeader
        title="Import from GitHub"
        titleId="intake-h"
        icon={<span aria-hidden="true" className="tx-icon-tile size-11"><FolderGit2 size={20} /></span>}
        meta="Import a snapshot of one commit using read-only access to your repository."
      />
      <ProjectTabs projectId={projectId} />

      <div className="mt-5 grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] xl:items-start">
        <section aria-labelledby="accounts-h" className="tx-panel">
          <h2 id="accounts-h" className="flex items-center gap-2 border-b border-border px-4 py-3 text-sm font-semibold">
            <ShieldCheck size={16} aria-hidden="true" className="text-accent" /> GitHub accounts
          </h2>

          {available.isPending && <LoadingBlock label="Loading the GitHub accounts…" rows={3} className="px-4 py-3" />}
          {available.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(available.error)}</p>}
          {available.isSuccess && accounts.length === 0 && (
            <p className="px-4 py-4 text-sm text-fg-muted">
              No GitHub account has given TraceX access yet. Install the TraceX GitHub App on the account that owns the
              repository, then come back to this screen and the account appears here.
            </p>
          )}
          {available.isSuccess && accounts.length > 0 && (
            <ul className="divide-y divide-border">
              {accounts.map((a) => {
                const known = connected.find((i) => i.installation_id === a.installation_id) ?? null;
                const busy = register.isPending && register.variables === a.installation_id;
                return (
                  <li key={a.installation_id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                    <span className="text-sm font-medium">{a.account_login ?? `Installation ${a.installation_id}`}</span>
                    {a.account_type !== null && <span className="text-xs text-fg-subtle">{a.account_type}</span>}
                    {a.suspended && <Badge tone="warn">suspended</Badge>}
                    {!a.suspended && a.registered && <Badge tone="ok">connected</Badge>}
                    {!a.suspended && !a.registered && <Badge tone="neutral">not connected</Badge>}
                    <span className="ml-auto text-xs text-fg-subtle">
                      {Object.entries(a.permissions).map(([scope, level]) => `${scope} ${level}`).join(" · ") || "no permissions recorded"}
                    </span>
                    {known !== null && (
                      <span className="w-full text-xs text-fg-subtle sm:w-auto">Connected {formatDate(known.created_at)}</span>
                    )}
                    {!a.registered && !a.suspended && (
                      <Button size="sm" variant="outline" disabled={busy} onClick={() => void connect(a.installation_id)}>
                        {busy ? "Connecting…" : "Connect"}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {register.isError && <p role="alert" className="px-4 pb-3 text-xs text-danger">{describeError(register.error)}</p>}
          {register.isSuccess && (
            <p role="status" className="px-4 pb-3 text-xs text-ok">
              {nameFor(register.data.installation_id)} is connected. Choose a repository to import.
            </p>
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

          <details className="border-t border-border px-4 py-3">
            <summary className="cursor-pointer text-xs text-fg-muted">Connection troubleshooting: register an installation id</summary>
            <form className="mt-3 flex flex-wrap items-end gap-3" noValidate onSubmit={(e) => void submitInstallation(e)}>
              <div className="min-w-[12rem] flex-1">
                <Label htmlFor={installationInputId}>Installation id</Label>
                <Input
                  id={installationInputId}
                  name="installation_id"
                  inputMode="numeric"
                  autoComplete="off"
                  value={installationId}
                  onChange={(e) => setInstallationId(e.target.value)}
                  disabled={register.isPending}
                  aria-describedby={installationHintId}
                  aria-invalid={installationError ? true : undefined}
                />
                <p id={installationHintId} className="mt-1 text-xs text-fg-subtle">
                  The number GitHub shows for the App installation, for when the account list above cannot be read. The
                  installation must grant contents and metadata read only.
                </p>
              </div>
              <Button type="submit" size="sm" variant="outline" disabled={register.isPending}>
                {register.isPending ? "Registering…" : "Register installation"}
              </Button>
            </form>
            {installationError && <p role="alert" className="mt-2 text-xs text-danger">{installationError}</p>}
          </details>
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
                <p className="mt-1 text-xs text-fg-subtle">This installation can read no repositories. Grant it one on GitHub, then register the installation again.</p>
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
