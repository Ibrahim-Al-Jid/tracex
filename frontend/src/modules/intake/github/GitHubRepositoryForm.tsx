import { GitBranch, Lock, PlayCircle } from "lucide-react";
import { useId } from "react";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { Button } from "../../../shared/ui/forms/button";
import { Label } from "../../../shared/ui/forms/label";
import { GitHubImportSummary } from "./GitHubImportSummary";
import type { useGitHubIntake } from "./useGitHubIntake";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const selectClass =
  "tx-native-select block h-9 w-full px-2 text-sm focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50";

export function GitHubRepositoryForm({ projectId, state }: { projectId: string; state: ReturnType<typeof useGitHubIntake> }) {
  const { active, chosen, connectionId, repository, ref, repositoryList, repositoryProblem, refs, resolved,
    selectedRepository, submitImport, importRepository, nameFor, setRef, selectConnection, selectRepository } = state;
  const repositorySelectId = useId();
  const refId = useId();

  return (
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
              onChange={(e) => selectConnection(e.target.value)}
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
            onChange={(e) => selectRepository(e.target.value)}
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
          {repositoryProblem !== null && <ErrorNotice className="mt-1 text-xs" message={repositoryProblem} />}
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
          {refs.isError && <ErrorNotice className="mt-1 text-xs" message={describeDisplayError(refs.error)} />}
          {selectedRepository !== null && resolved.isPending && (
            <p role="status" className="mt-1 text-xs text-fg-muted">Resolving the commit…</p>
          )}
          {resolved.isError && <ErrorNotice className="mt-1 text-xs" message={describeDisplayError(resolved.error)} />}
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
      <GitHubImportSummary projectId={projectId} repository={selectedRepository?.full_name} result={importRepository} />
    </section>
  );
}
