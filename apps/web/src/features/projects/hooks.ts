import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createProject, deleteProject, getProject, listProjects, renameProject, restoreProject } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";

/** Query keys carry the account so a switched identity can never read another account's cache. */
export const projectKeys = {
  all: (account: string) => ["account", account, "projects"] as const,
  one: (account: string, id: string) => ["account", account, "projects", id] as const,
};

export function useProjects() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: projectKeys.all(account_id), queryFn: () => listProjects(client) });
}

export function useProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: projectKeys.one(account_id, id), queryFn: () => getProject(client, id) });
}

export function useCreateProject() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => createProject(client, name),
    onSuccess: () => qc.invalidateQueries({ queryKey: projectKeys.all(account_id) }),
  });
}

/**
 * Renaming answers with the project itself, so the workspace shows the new name at once and the list catches up. Both
 * caches are updated because the rail reads the list while the workspace reads the one project.
 */
export function useRenameProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => renameProject(client, id, name),
    onSuccess: (project) => {
      qc.setQueryData(projectKeys.one(account_id, id), project);
      return qc.invalidateQueries({ queryKey: projectKeys.all(account_id) });
    },
  });
}

/** Deleting starts the restore window, so the list has to be re-read: the project stays, its state changes. */
export function useDeleteProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => deleteProject(client, id),
    onSuccess: () => qc.invalidateQueries({ queryKey: projectKeys.all(account_id) }),
  });
}

export function useRestoreProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => restoreProject(client, id),
    onSuccess: (project) => {
      qc.setQueryData(projectKeys.one(account_id, id), project);
      return qc.invalidateQueries({ queryKey: projectKeys.all(account_id) });
    },
  });
}
