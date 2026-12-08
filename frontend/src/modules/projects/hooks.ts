import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { ApiError } from "../../shared/api/errors";
import { createProject, deleteProject, getProject, listProjects, renameProject, restoreProject } from "./api";
import { useApiClient } from "../../shared/api/useApiClient";
import { describeError } from "../../shared/utilities/errors";
import { readEveryPage } from "../../shared/api/pagination";
import { useSession } from "../authentication/session";
import { forgetDelete, forgetRefusal, rememberDelete, rememberRefusal } from "./restore-window";

/** Query keys carry the account so a switched identity can never read another account's cache. */
export const projectKeys = {
  all: (account: string) => ["account", account, "projects"] as const,
  one: (account: string, id: string) => ["account", account, "projects", id] as const,
};

export function useProjects() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: projectKeys.all(account_id),
    queryFn: async ({ signal }) => ({ items: await readEveryPage((cursor) => listProjects(client, cursor, signal)), next_cursor: null }),
  });
}

export function useProject(id: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: projectKeys.one(account_id, id), queryFn: ({ signal }) => getProject(client, id, signal) });
}

/**
 * Warms one project's own data when the reader points at it, so opening it is a render rather than a wait. Intent is a
 * hover or a focus, not a page load: a list of twenty projects should fetch nothing until someone reaches for one.
 */
export function usePrefetchProject() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useCallback(
    (id: string) => {
      void qc.prefetchQuery({
        queryKey: projectKeys.one(account_id, id),
        queryFn: ({ signal }) => getProject(client, id, signal),
        staleTime: 30_000,
      });
    },
    [account_id, client, qc],
  );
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
      rememberDelete(id, qc.getQueryData<{ name: string }>(projectKeys.one(account_id, id))?.name ?? fallbackName);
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
      forgetDelete(id);
      forgetRefusal(id);
      qc.setQueryData(projectKeys.one(account_id, id), project);
      return qc.invalidateQueries({ queryKey: projectKeys.all(account_id) });
    },
    // A closed window (410) or a project that is no longer there (404) is the end of the window, so the note that opened
    // this screen is dropped: nothing is left to restore, and the next visit says the project is not there.
    onError: (error) => {
      if (!(error instanceof ApiError) || (error.status !== 410 && error.status !== 404)) return;
      forgetDelete(id);
      rememberRefusal(id, describeError(error));
    },
  });
}
