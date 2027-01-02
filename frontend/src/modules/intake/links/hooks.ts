import { projectKey } from "../../../shared/lib/query-keys";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication";
import { createLink, listLinks, type ArtifactLink, type LinkBody } from "./api";

export function linkKeys(account: string, projectId: string) {
  return [...projectKey(account, projectId), "artifact-links"] as const;
}

export function useLinks(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: linkKeys(account_id, projectId),
    queryFn: ({ pageParam, signal }) => listLinks(client, projectId, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
}

/**
 * The write re-reads the list afterwards rather than adding the row locally: the verdict is the server's, and a
 * mismatch is a stored row the reader has to see, not an error the screen can infer.
 */
export function useCreateLink(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: LinkBody): Promise<ArtifactLink> => createLink(client, projectId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: linkKeys(account_id, projectId) }),
  });
}
