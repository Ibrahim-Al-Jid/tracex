import { ShieldCheck } from "lucide-react";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { Badge } from "../../../shared/ui/data-display/badge";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { Button } from "../../../shared/ui/forms/button";
import { gitHubInstallPath } from "./api";
import { githubErrorMessage } from "./hooks";
import type { useGitHubIntake } from "./useGitHubIntake";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function GitHubAccountsPanel({ projectId, state }: { projectId: string; state: ReturnType<typeof useGitHubIntake> }) {
  const { active, connected, available, accounts, returnedConnection, returnError, chosen, nameFor } = state;
  return (
    <section aria-labelledby="accounts-h" className="tx-panel">
      <h2 id="accounts-h" className="flex items-center gap-2 border-b border-border px-4 py-3 text-sm font-semibold">
        <ShieldCheck size={16} aria-hidden="true" className="text-accent" /> GitHub accounts
      </h2>

      <div className="space-y-2 px-4 py-3">
        <Button asChild size="sm">
          <a href={gitHubInstallPath(projectId)}>Connect GitHub</a>
        </Button>
        {returnError && <ErrorNotice className="text-sm" message={githubErrorMessage(returnError)} />}
        {returnedConnection !== null && returnError === null && chosen !== null && (
          <p role="status" className="text-sm text-ok">GitHub is connected. Choose a repository to import.</p>
        )}
      </div>
      {available.isPending && <LoadingBlock label="Loading the GitHub accounts…" rows={3} className="px-4 py-3" />}
      {available.isError && !returnError && <ErrorNotice className="px-4 py-3 text-sm" message={describeDisplayError(available.error)} />}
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
  );
}
