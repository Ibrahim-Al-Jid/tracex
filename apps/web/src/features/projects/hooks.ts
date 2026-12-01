import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createProject, getProject, listProjects } from "../../api/client";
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
