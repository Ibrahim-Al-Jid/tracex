import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../../shared/api/errors";
import { createProject, deleteProject, getProject, listProjects, renameProject, restoreProject } from "./api";
import type { Project } from "./api";
import { useApiClient } from "../../shared/api/useApiClient";
import { readUpTo } from "../../shared/api/pagination";
import { useSession } from "../authentication";
import { forgetDelete, forgetRefusal, rememberDelete, rememberRefusal } from "./restore-window";
import { accountKey } from "../../shared/lib/query-keys";

/** Query keys carry the account so a switched identity can never read another account's cache. */
const projectKeys = {
  all: (account: string) => accountKey(account, "projects"),
  one: (account: string, id: string) => accountKey(account, "projects", id),
};

export function useProjects() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: projectKeys.all(account_id),
    // A capped read rather than every page: the list filters and sorts on the client, so it needs the rows, not every
    // row that will ever exist. `truncated` is what the screen says when it left some out.
    queryFn: async ({ signal }) => {
      const { items, truncated } = await readUpTo((cursor) => listProjects(client, cursor, signal));
      return { items, next_cursor: null, truncated };
    },
  });
}

export function useProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: projectKeys.one(account_id, id), queryFn: ({ signal }) => getProject(client, id, signal) });
}

/**
 * The project the workspace has already loaded, read without asking for it again. A screen that shows the project's
 * name in its title needs the name, not a second request, and it has to follow the cache when the name changes.
 */
export function useCachedProject(id: string): string | undefined {
  const client = useApiClient();
  const { account_id } = useSession();
  // `enabled: false` is the point: the screen that shows the project is the one that asks for it, and this reads what
  // that screen put in the cache. When the name changes, the cache changes and the title follows it.
  return useQuery<Project>({
    queryKey: projectKeys.one(account_id, id),
    queryFn: ({ signal }) => getProject(client, id, signal),
    enabled: false,
  }).data?.name;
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

/**
 * Deleting starts the restore window. The window is noted before the list is re-read, because the re-read is what makes
 * the project unreadable: the workspace gets a 404 from then on, and the note is all it has left to offer a restore.
 */
export function useDeleteProject(id: string, fallbackName = "") {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => deleteProject(client, id),
    onSuccess: () => {
      rememberDelete(account_id, id, qc.getQueryData<{ name: string }>(projectKeys.one(account_id, id))?.name ?? fallbackName);
      return qc.invalidateQueries({ queryKey: projectKeys.all(account_id) });
    },
  });
}

export function useRestoreProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => restoreProject(client, id),
    onSuccess: (project) => {
      forgetDelete(account_id, id);
      forgetRefusal(account_id, id);
      qc.setQueryData(projectKeys.one(account_id, id), project);
      return qc.invalidateQueries({ queryKey: projectKeys.all(account_id) });
    },
    // A closed window (410) or a project that is no longer there (404) is the end of the window, so the note that opened
    // this screen is dropped: nothing is left to restore, and the next visit says the project is not there.
    onError: (error) => {
      if (!(error instanceof ApiError) || (error.status !== 410 && error.status !== 404)) return;
      forgetDelete(account_id, id);
      rememberRefusal(account_id, id, error.status);
    },
  });
}
