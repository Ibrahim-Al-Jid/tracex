import { gitHubInstallPath } from "../github/api";
import { GitBranch } from "lucide-react";
import { useSearchParams } from "react-router";
import { Badge } from "../../../shared/ui/data-display/badge";
import { Button } from "../../../shared/ui/forms/button";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { githubErrorMessage, useAvailableGitHubInstallations, useGitHubInstallations } from "../github/hooks";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function GitHubSection() {
  const [params] = useSearchParams();
  const connections = useGitHubInstallations();
  const accounts = useAvailableGitHubInstallations();
  const error = params.get("github_error");
  const rows = connections.data?.items ?? [];

  return (
    <section aria-labelledby="settings-github-h" className="tx-panel max-w-2xl space-y-4 p-5">
      <h2 id="settings-github-h" className="flex items-center gap-2 text-base font-semibold">
        <GitBranch size={20} aria-hidden="true" /> GitHub accounts
      </h2>
      <p className="text-sm text-fg-muted">Connect your account to import the repositories you grant access to.</p>
      <Button asChild size="sm"><a href={gitHubInstallPath()}>Connect GitHub</a></Button>
      {error && <ErrorNotice className="text-sm" message={githubErrorMessage(error)} />}
      {params.has("github_connection") && !error && <p role="status" className="text-sm text-ok">GitHub is connected.</p>}
      {connections.isPending && <LoadingBlock label="Loading GitHub accounts…" rows={2} />}
      {!error && (connections.isError || accounts.isError) && (
        <ErrorNotice className="text-sm" message={describeDisplayError(connections.error ?? accounts.error)} />
      )}
      {connections.isSuccess && rows.length === 0 && <p className="text-sm text-fg-muted">No GitHub accounts connected.</p>}
      {rows.length > 0 && (
        <ul className="divide-y divide-border border-t border-border">
          {rows.map((connection) => (
            <li key={connection.id} className="flex items-center justify-between gap-3 py-3 text-sm">
              <span>{accounts.data?.items.find((item) => item.installation_id === connection.installation_id)?.account_login ?? "GitHub account"}</span>
              <Badge tone={connection.state === "active" ? "ok" : "warn"}>{connection.state === "active" ? "Connected" : connection.state}</Badge>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
