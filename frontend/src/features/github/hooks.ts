import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  createAsset,
  importGitHubRepository,
  listAssets,
  listAvailableGitHubInstallations,
  listGitHubInstallations,
  listGitHubRefs,
  listGitHubRepositories,
  registerGitHubInstallation,
  resolveGitHubRef,
  type GitHubIntake,
  type GitHubIntakeBody,
} from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";
import { artifactKeys } from "../uploads/hooks";

export const githubKeys = {
  available: (account: string) => ["account", account, "github", "available"] as const,
  installations: (account: string) => ["account", account, "github", "installations"] as const,
  repositories: (account: string, connectionId: string) =>
    ["account", account, "github", "installations", connectionId, "repositories"] as const,
  refs: (account: string, connectionId: string, repository: string) =>
    ["account", account, "github", "installations", connectionId, "refs", repository] as const,
  resolved: (account: string, connectionId: string, repository: string, ref: string | null) =>
    ["account", account, "github", "installations", connectionId, "resolve", repository, ref ?? "default"] as const,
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
    queryFn: () => listAvailableGitHubInstallations(client),
    retry: false,
  });
}

export function useGitHubInstallations() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: githubKeys.installations(account_id), queryFn: () => listGitHubInstallations(client) });
}

export function useRegisterGitHubInstallation() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (installationId: string) => registerGitHubInstallation(client, installationId),
    // Registering moves the account from "the App can see it" to "this account may read through it".
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: githubKeys.installations(account_id) }),
        qc.invalidateQueries({ queryKey: githubKeys.available(account_id) }),
      ]),
  });
}

/** Nothing is asked of GitHub until an installation is chosen. */
export function useGitHubRepositories(connectionId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: githubKeys.repositories(account_id, connectionId ?? "none"),
    queryFn: () => listGitHubRepositories(client, connectionId ?? ""),
    enabled: connectionId !== null,
  });
}

/** The branches and tags of the repository being imported from. Nothing is asked of GitHub until one is chosen. */
export function useGitHubRefs(connectionId: string | null, repository: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: githubKeys.refs(account_id, connectionId ?? "none", repository ?? "none"),
    queryFn: () => listGitHubRefs(client, connectionId ?? "", repository ?? ""),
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
    queryFn: () => resolveGitHubRef(client, connectionId ?? "", repository ?? "", ref),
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
  const find = async () => (await listAssets(client, projectId)).items.find((a) => a.identifier === identifier)?.id ?? null;
  const existing = await find();
  if (existing !== null) return existing;
  try {
    return (await createAsset(client, projectId, identifier)).id;
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      const raced = await find();
      if (raced !== null) return raced;
    }
    throw error;
  }
}

export function useImportRepository(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Omit<GitHubIntakeBody, "asset_id">): Promise<GitHubIntake> => {
      const assetId = await ensureAssetId(client, projectId, body.repository);
      return importGitHubRepository(client, projectId, { ...body, asset_id: assetId });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: artifactKeys(account_id, projectId) }),
    // GitHub withdrawing access marks the connection revoked on the server; read the list again so it shows that.
    onError: (error) => {
      if (isAccessRevoked(error)) void qc.invalidateQueries({ queryKey: githubKeys.installations(account_id) });
    },
  });
}
