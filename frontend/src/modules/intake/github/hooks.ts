import { accountKey } from "../../../shared/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../../../shared/api/errors";
import { importGitHubRepository, listAvailableGitHubInstallations, listGitHubInstallations, listGitHubRefs, listGitHubRepositories, resolveGitHubRef, type GitHubIntake, type GitHubIntakeBody } from "./api";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication";
import { artifactKeys } from "../archive/hooks";
import { createSourceAsset, findSourceAsset } from "../assets/api";

export const githubKeys = {
  available: (account: string) => accountKey(account, "github", "available"),
  installations: (account: string) => accountKey(account, "github", "installations"),
  repositories: (account: string, connectionId: string) =>
    [...accountKey(account, "github", "installations"), connectionId, "repositories"] as const,
  refs: (account: string, connectionId: string, repository: string) =>
    [...accountKey(account, "github", "installations"), connectionId, "refs", repository] as const,
  resolved: (account: string, connectionId: string, repository: string, ref: string | null) =>
    [...accountKey(account, "github", "installations"), connectionId, "resolve", repository, ref ?? "default"] as const,
};

/** The server answers 409 and marks the installation revoked when GitHub withdraws its access. */
export const isAccessRevoked = (error: unknown) => error instanceof ApiError && error.status === 409 && error.code === "github_access_revoked";

/** The accounts the App can see. Connecting one is what turns it into an installation this account may read through. */
export function useAvailableGitHubInstallations() {
  const client = useApiClient();
  const { account_id } = useSession();
  // A deployment with no App configured answers 503; retrying that hides the reason behind a loading line, so it is read
  // once and reported.
  return useQuery({
    queryKey: githubKeys.available(account_id),
    queryFn: ({ signal }) => listAvailableGitHubInstallations(client, signal),
    retry: false,
  });
}

export function useGitHubInstallations() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: githubKeys.installations(account_id), queryFn: ({ signal }) => listGitHubInstallations(client, signal) });
}

/** Nothing is asked of GitHub until an installation is chosen. */
export function useGitHubRepositories(connectionId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: githubKeys.repositories(account_id, connectionId ?? "none"),
    queryFn: ({ signal }) => listGitHubRepositories(client, connectionId ?? "", signal),
    enabled: connectionId !== null,
  });
}

/** The branches and tags of the repository being imported from. Nothing is asked of GitHub until one is chosen. */
export function useGitHubRefs(connectionId: string | null, repository: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: githubKeys.refs(account_id, connectionId ?? "none", repository ?? "none"),
    queryFn: ({ signal }) => listGitHubRefs(client, connectionId ?? "", repository ?? "", signal),
    enabled: connectionId !== null && repository !== null,
  });
}

/**
 * The commit a ref names right now, so the screen can say which immutable commit the review will read before it starts.
 * An empty ref asks for the repository's default branch.
 */
export function useResolvedGitHubRef(connectionId: string | null, repository: string | null, ref: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: githubKeys.resolved(account_id, connectionId ?? "none", repository ?? "none", ref),
    queryFn: ({ signal }) => resolveGitHubRef(client, connectionId ?? "", repository ?? "", ref, signal),
    enabled: connectionId !== null && repository !== null,
    retry: false,
  });
}

/**
 * A source asset is one entry in a project's list of sources, named by the user, and an import needs one. The
 * repository name is that name, so a second import of the same repository lands on the same asset; a concurrent
 * create that wins the race is answered by reading the asset back.
 */
async function ensureAssetId(client: ReturnType<typeof useApiClient>, projectId: string, identifier: string): Promise<string> {
  const signal = client.sessionSignal;
  const existing = await findSourceAsset(client, projectId, identifier);
  signal.throwIfAborted();
  return existing ?? await createSourceAsset(client, projectId, identifier);
}

export function useImportRepository(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Omit<GitHubIntakeBody, "asset_id">): Promise<GitHubIntake> => {
      const signal = client.sessionSignal;
      const assetId = await ensureAssetId(client, projectId, body.repository);
      signal.throwIfAborted();
      return importGitHubRepository(client, projectId, { ...body, asset_id: assetId });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: artifactKeys(account_id, projectId) }),
    // GitHub withdrawing access marks the connection revoked on the server; read the list again so it shows that.
    onError: (error) => {
      if (isAccessRevoked(error)) void qc.invalidateQueries({ queryKey: githubKeys.installations(account_id) });
    },
  });
}

const githubErrors: Record<string, string> = {
  github_not_configured: "GitHub App credentials are missing on this server.",
  github_install_state_invalid: "This GitHub connection attempt expired. Click Connect GitHub to try again.",
  github_install_requested: "GitHub is waiting for an organization owner to approve the installation.",
  github_install_incomplete: "GitHub did not complete the connection. Try again.",
  github_authorization_denied: "GitHub authorization was cancelled or denied.",
  github_authorization_failed: "GitHub authorization could not be verified. Try again.",
  github_personal_installation_missing: "This account has no usable TraceX GitHub App installation. Install it on your personal account or an organization, then reconnect.",
  github_permissions_not_read_only: "The GitHub App must grant read-only access.",
  github_access_revoked: "GitHub no longer grants access to this installation.",
};

export function githubErrorMessage(code: string) {
  return githubErrors[code] ?? "TraceX could not connect to GitHub. Check the App setup and try again.";
}
