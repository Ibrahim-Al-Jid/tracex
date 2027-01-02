import { projectKey } from "../../../shared/lib/query-keys";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication";
import { createPolicyAsset, findPolicyAsset, listPolicies, storePolicy, type StoredPolicy } from "./api";

export function policyKeys(account: string, projectId: string, assetId: string) {
  return [...projectKey(account, projectId), "policies", assetId] as const;
}

export function usePolicies(projectId: string, assetId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: policyKeys(account_id, projectId, assetId ?? ""),
    queryFn: ({ pageParam, signal }) => listPolicies(client, projectId, assetId ?? "", pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: assetId !== null && assetId !== "",
  });
}

/**
 * Store one version, creating the policy's own asset first when the project has none.
 *
 * The asset is the flow's, not the reader's: a policy screen that refused until someone had created an asset of kind
 * `policy` elsewhere would be asking the reader to do the screen's job on a screen that cannot do it.
 */
export function useStorePolicy(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ identifier, label, document }: { identifier: string; label: string; document: Blob })
      : Promise<StoredPolicy> => {
      const existing = await findPolicyAsset(client, projectId, identifier);
      const assetId = existing?.id ?? (await createPolicyAsset(client, projectId, identifier)).id;
      return storePolicy(client, projectId, assetId, label, document);
    },
    onSuccess: (_stored, variables) => {
      void qc.invalidateQueries({ queryKey: [...projectKey(account_id, projectId), "assets"] });
      void qc.invalidateQueries({ queryKey: [...projectKey(account_id, projectId), "policies"] });
      // The versions list is keyed on the policy's asset, and the first store is what creates it, so the lookup that
      // finds that asset has to be refreshed too: without this the list stayed disabled and the version the reader had
      // just stored never appeared under it.
      void qc.invalidateQueries({ queryKey: [...projectKey(account_id, projectId), "policy-asset"] });
      void variables;
    },
  });
}

/** The policy asset for an identifier, or null when the project has none yet: the flow creates it on first store. */
export function usePolicyAsset(projectId: string, identifier: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...projectKey(account_id, projectId), "policy-asset", identifier] as const,
    queryFn: () => findPolicyAsset(client, projectId, identifier),
    enabled: identifier.trim().length > 0,
  });
}
