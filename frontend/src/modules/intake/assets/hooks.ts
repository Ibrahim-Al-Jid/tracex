import { projectKey } from "../../../shared/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication";
import { declareAsset, listAssets, type Asset, type AssetDeclarationBody } from "./api";

export function assetKeys(account: string, projectId: string) {
  return [...projectKey(account, projectId), "assets"] as const;
}

export function useAssets(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: assetKeys(account_id, projectId), queryFn: ({ signal }) => listAssets(client, projectId, null, signal) });
}

/**
 * The declaration is the owner's, so it is written straight through and the list is re-read afterwards: a weight the
 * server adjusts (or refuses) is what the next review uses, not what the screen hoped for.
 */
export function useDeclareAsset(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ assetId, body }: { assetId: string; body: AssetDeclarationBody }): Promise<Asset> =>
      declareAsset(client, projectId, assetId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: assetKeys(account_id, projectId) }),
  });
}
