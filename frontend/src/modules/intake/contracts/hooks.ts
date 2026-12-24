import { useMutation, useQuery } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { projectKey } from "../../../shared/lib/query-keys";
import { useSession } from "../../authentication";
import { findAsset, storeContract, type Contract } from "./api";

export function contractKeys(account: string, projectId: string, assetId: string) {
  return [...projectKey(account, projectId), "contracts", assetId] as const;
}

/** The asset the screen is for, so the screen can say which asset it is about and refuse to store against another kind. */
export function useAsset(projectId: string, assetId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...contractKeys(account_id, projectId, assetId), "asset"] as const,
    queryFn: () => findAsset(client, projectId, assetId),
    enabled: projectId !== "" && assetId !== "",
  });
}

/**
 * One stored contract, the answer the route gave. There is no route that reads a stored contract back - the contract
 * declares the POST alone - so the answer is the only record of it and nothing is re-read or invalidated here.
 */
export function useStoreContract(projectId: string, assetId: string) {
  const client = useApiClient();
  return useMutation({
    mutationFn: ({ label, document }: { label: string; document: Blob }): Promise<Contract> =>
      storeContract(client, projectId, assetId, label, document),
  });
}
