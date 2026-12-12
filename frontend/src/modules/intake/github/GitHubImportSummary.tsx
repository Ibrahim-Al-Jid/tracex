import { Link } from "react-router";
import { describeDisplayError } from "../../../shared/utilities/errors";
import type { useGitHubIntake } from "./useGitHubIntake";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function GitHubImportSummary({ projectId, repository, result }: {
  projectId: string;
  repository?: string;
  result: ReturnType<typeof useGitHubIntake>["importRepository"];
}) {
  return (
    <>
      {result.isPending && <p role="status" className="mt-3 text-xs text-fg-muted">Reading {repository} from GitHub…</p>}
      {result.isError && <ErrorNotice className="mt-3 text-xs" message={describeDisplayError(result.error)} />}
      {result.isSuccess && (
        <div role="status" className="mt-3 rounded-md border border-ok/40 bg-ok-soft px-3 py-2 text-xs text-ok">
          <p>
            Imported {result.data.repository} at <span className="font-mono">{result.data.commit.slice(0, 12)}</span> from {result.data.ref}.
            {result.data.reused ? " The same files were already stored, so they were reused." : ""}
          </p>
          <p className="mt-1">
            <Link to={`/projects/${projectId}/overview`} className="underline underline-offset-2">Start a scan on the imported snapshot</Link>
          </p>
        </div>
      )}
    </>
  );
}
