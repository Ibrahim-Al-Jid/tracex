import { readEveryPage } from "../../../shared/api/pagination";
import { projectKey } from "../../../shared/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication";
import { createAssetOfKind, declareAsset, listAssets, type Asset, type AssetDeclarationBody } from "./api";

export function assetKeys(account: string, projectId: string) {
  return [...projectKey(account, projectId), "assets"] as const;
}

export function useAssets(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: assetKeys(account_id, projectId),
    queryFn: async ({ signal }) => ({
      items: await readEveryPage((cursor) => listAssets(client, projectId, cursor, signal)),
      next_cursor: null,
    }),
  });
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

/** Creating an asset of a kind the reader picks. The list is re-read afterwards, because the server decides the row. */
export function useCreateAsset(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ identifier, kind }: { identifier: string; kind: Asset["kind"] }): Promise<Asset> =>
      createAssetOfKind(client, projectId, identifier, kind),
    onSuccess: () => qc.invalidateQueries({ queryKey: assetKeys(account_id, projectId) }),
  });
}
