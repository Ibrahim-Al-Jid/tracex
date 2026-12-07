import { useEffect, useRef } from "react";
import { Link } from "react-router";
import type { Project } from "../../api/client";
import { Button } from "../../components/ui/button";
import { describeError } from "../../lib/errors";
import { useAvailableGitHubInstallations, useRegisterGitHubInstallation } from "./hooks";

/**
 * GitHub sends a person back to the projects screen after they install the App, with the installation id in the
 * address. The return is not a screen of its own: it registers what GitHub just granted, names the account in the
 * words GitHub uses for it, and offers the projects to import into. The id is registered once per return, so a reload
 * does not ask the server for the same thing again.
 */
export function GitHubReturnNotice({
  installationId,
  projects,
  onDismiss,
}: {
  installationId: string;
  projects: Project[];
  onDismiss: () => void;
}) {
  const register = useRegisterGitHubInstallation();
  const available = useAvailableGitHubInstallations();
  const started = useRef<string | null>(null);
  const registerInstallation = register.mutateAsync;

  useEffect(() => {
    if (started.current === installationId) return;
    started.current = installationId;
    // The failure is shown below from the mutation's own state, so nothing is thrown past this point.
    registerInstallation(installationId).catch(() => {});
  }, [installationId, registerInstallation]);

  const login = available.data?.items.find((a) => a.installation_id === installationId)?.account_login ?? null;
  const name = login ?? `Installation ${installationId}`;

  return (
    <section aria-labelledby="github-return-h" className="mt-6 rounded-lg border border-border bg-surface p-4">
      <h2 id="github-return-h" className="text-sm font-semibold">GitHub</h2>

      {register.isPending && <p role="status" className="mt-2 text-sm text-fg-muted">Connecting GitHub…</p>}

      {register.isError && (
        <>
          <p role="alert" className="mt-2 text-sm text-danger">{describeError(register.error)}</p>
          <p className="mt-1 text-xs text-fg-subtle">
            You can register the installation id on a project&apos;s import screen, under connection troubleshooting.
          </p>
        </>
      )}

      {register.isSuccess && (
        <div role="status" className="mt-2 text-sm text-ok">
          <p>{name} is connected. Choose a project to import a repository into.</p>
          {projects.length > 0 ? (
            <ul className="mt-2 flex flex-wrap gap-2">
              {projects.map((p) => (
                <li key={p.id}>
                  <Button asChild variant="outline" size="sm">
                    <Link to={`/projects/${p.id}/intake`}>Import into {p.name}</Link>
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 text-xs text-fg-subtle">You have no project yet. Create one, then import a repository into it.</p>
          )}
        </div>
      )}

      <Button variant="ghost" size="sm" className="mt-2" onClick={onDismiss}>Dismiss</Button>
    </section>
  );
}
