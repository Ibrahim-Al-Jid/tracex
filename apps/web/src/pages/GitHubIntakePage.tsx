// Owner 2, G1 (Phase 1): read one granted repository at one commit into the project (docs/foundation/github-intake.md).
import { ChevronRight, FolderGit2, GitBranch, Lock, PlayCircle, ShieldCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import {
  isAccessRevoked,
  githubKeys,
  useGitHubInstallations,
  useGitHubRepositories,
  useImportRepository,
  useRegisterGitHubInstallation,
} from "../features/github/hooks";
import { useSession } from "../features/auth/session";
import { useProject } from "../features/projects/hooks";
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

  const active = (installations.data?.items ?? []).filter((i) => i.state === "active");
  const chosen = active.find((i) => i.id === connectionId) ?? null;
  const repositoryList = useGitHubRepositories(chosen?.id ?? null);
  const importRepository = useImportRepository(projectId);
  const selectedRepository = repositoryList.data?.items.find((r) => r.full_name === repository) ?? null;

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

  if (project.isPending) return <p role="status">Loading…</p>;
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <p role="alert">This project does not exist or you do not have access.</p>;
  }
  if (project.isError) return <p role="alert">{describeError(project.error)}</p>;

  return (
    <section aria-labelledby="intake-h">
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data.name}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Import from GitHub</span>
      </nav>

      <h1 id="intake-h" className="mt-2 flex items-center gap-2 text-2xl font-semibold tracking-tight">
        <FolderGit2 size={20} aria-hidden="true" /> Import from GitHub
      </h1>
      <p className="mt-1 text-sm text-fg-muted">
        Read one repository at one commit into this project, as a snapshot a scan can run against. Access is read-only:
        nothing is written back and nothing is cloned onto your machine.
      </p>

      <section aria-labelledby="installations-h" className="mt-6 rounded-lg border border-border bg-surface">
        <h2 id="installations-h" className="flex items-center gap-2 border-b border-border px-4 py-3 text-sm font-semibold">
          <ShieldCheck size={15} aria-hidden="true" className="text-accent" /> Installations
        </h2>

        {installations.isPending && <p role="status" className="px-4 py-3 text-sm text-fg-muted">Loading…</p>}
        {installations.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(installations.error)}</p>}
        {installations.isSuccess && installations.data.items.length === 0 && (
          <p className="px-4 py-4 text-sm text-fg-muted">
            No installation yet. Install the TraceX GitHub App on the account that owns the repository, then register the
            installation id below.
          </p>
        )}
        {installations.isSuccess && installations.data.items.length > 0 && (
          <ul className="divide-y divide-border">
            {installations.data.items.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <span className="text-sm font-medium">Installation {i.installation_id}</span>
                <Badge tone={i.state === "active" ? "ok" : "neutral"}>{i.state}</Badge>
                <span className="font-mono text-[0.6875rem] text-fg-subtle">{i.id.slice(0, 8)}</span>
                <span className="ml-auto text-xs text-fg-subtle">
                  {Object.entries(i.permissions).map(([scope, level]) => `${scope} ${level}`).join(" · ") || "no permissions recorded"}
                </span>
                <span className="w-full text-xs text-fg-subtle sm:w-auto">Registered {formatDate(i.created_at)}</span>
              </li>
            ))}
          </ul>
        )}

        <form className="flex flex-wrap items-end gap-3 border-t border-border px-4 py-3" noValidate onSubmit={(e) => void submitInstallation(e)}>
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
              The number GitHub shows for the App installation. It must grant contents and metadata read only.
            </p>
          </div>
          <Button type="submit" size="sm" disabled={register.isPending}>
            {register.isPending ? "Registering…" : "Register installation"}
          </Button>
        </form>
        {installationError && <p role="alert" className="px-4 pb-3 text-xs text-danger">{installationError}</p>}
        {register.isError && <p role="alert" className="px-4 pb-3 text-xs text-danger">{describeError(register.error)}</p>}
        {register.isSuccess && <p role="status" className="px-4 pb-3 text-xs text-ok">Installation {register.data.installation_id} is registered.</p>}
      </section>

      <section aria-labelledby="import-h" className="mt-4 rounded-lg border border-border bg-surface p-4">
        <h2 id="import-h" className="flex items-center gap-2 text-sm font-semibold">
          <GitBranch size={15} aria-hidden="true" className="text-accent" /> Repository and commit
        </h2>
        <p className="mt-1 text-xs text-fg-muted">Pick a repository the installation can read, and the commit to import. The default branch is used when you name none.</p>

        {active.length === 0 && (
          <p className="mt-2 text-xs text-fg-subtle">Register an active installation above to choose a repository.</p>
        )}

        <form className="mt-3 space-y-3" noValidate onSubmit={(e) => void submitImport(e)}>
          {active.length > 1 && (
            <div className="max-w-md">
              <Label htmlFor="intake-installation">Installation</Label>
              <select
                id="intake-installation"
                className={selectClass}
                value={connectionId ?? ""}
                onChange={(e) => { setConnectionId(e.target.value); setRepository(""); setRevokedNotice(null); }}
              >
                {active.map((i) => (
                  <option key={i.id} value={i.id}>Installation {i.installation_id}</option>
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
              onChange={(e) => setRepository(e.target.value)}
              disabled={chosen === null || repositoryList.isPending}
            >
              <option value="">{repositoryList.isPending ? "Loading repositories…" : "Choose a repository"}</option>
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
            <Label htmlFor={refId}>Ref</Label>
            <Input
              id={refId}
              name="ref"
              autoComplete="off"
              value={ref}
              placeholder={selectedRepository?.default_branch ?? "default branch"}
              onChange={(e) => setRef(e.target.value)}
              disabled={importRepository.isPending}
              aria-describedby={`${refId}-hint`}
            />
            <p id={`${refId}-hint`} className="mt-1 text-xs text-fg-subtle">A branch, tag or commit. Leave it empty for the repository&apos;s default branch.</p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={importRepository.isPending || chosen === null || selectedRepository === null}>
              <PlayCircle size={14} aria-hidden="true" /> {importRepository.isPending ? "Importing…" : "Import repository"}
            </Button>
            {selectedRepository?.private && (
              <span className="flex items-center gap-1 text-xs text-fg-subtle"><Lock size={12} aria-hidden="true" /> Private repository</span>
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
    </section>
  );
}
