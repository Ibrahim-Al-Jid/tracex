import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createAsset, createUploadIntent, declareAsset, finalizeUpload, getInventory, listArtifacts, listAssets, type Asset, type AssetDeclarationBody, type FinalizedArtifact } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { readEveryPage } from "../../lib/pages";
import { useSession } from "../auth/session";
import { sha256Hex } from "../../lib/digest";

export function artifactKeys(account: string, projectId: string) {
  return ["account", account, "projects", projectId, "artifacts"] as const;
}

export function inventoryKeys(account: string, projectId: string, artifactVersionId: string) {
  return ["account", account, "projects", projectId, "inventory", artifactVersionId] as const;
}

/** One artifact version's file inventory, one page at a time, on the cursor the API answers with. */
export function useInventory(projectId: string, artifactVersionId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: inventoryKeys(account_id, projectId, artifactVersionId),
    queryFn: ({ pageParam }) => getInventory(client, projectId, artifactVersionId, { cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: projectId !== "" && artifactVersionId !== "",
    retry: false,
  });
}

export function assetKeys(account: string, projectId: string) {
  return ["account", account, "projects", projectId, "assets"] as const;
}

export function useAssets(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: assetKeys(account_id, projectId), queryFn: () => listAssets(client, projectId) });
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

/**
 * Every snapshot of the project, newest first. The API pages them oldest first, so the pages are read to the end and put
 * in the order the screens read: the inventory opens the latest snapshot, not the first one uploaded.
 */
export function useArtifacts(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: artifactKeys(account_id, projectId),
    queryFn: async () => {
      const items = await readEveryPage((cursor) => listArtifacts(client, projectId, { cursor }));
      return { items: items.reverse(), next_cursor: null };
    },
  });
}

export type UploadStage = "hashing" | "intent" | "uploading" | "finalizing";

/**
 * The upload flow the API defines: asset -> upload intent (pinned digest and size) -> PUT content -> finalize.
 * Each step is a separate request, so a failure says which step failed instead of "upload failed".
 */
export function useUploadArchive(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ file, onStage, onProgress }: { file: File; onStage: (s: UploadStage) => void; onProgress: (p: number) => void }): Promise<FinalizedArtifact> => {
      onStage("hashing");
      const digest = await sha256Hex(file);
      onStage("intent");
      const identifier = file.name.replace(/[^A-Za-z0-9._ /-]/g, "_").slice(0, 200) || "upload.zip";
      const asset = await createAsset(client, projectId, identifier);
      const intent = await createUploadIntent(client, projectId, { asset_id: asset.id, expected_size: file.size, expected_digest: digest });
      onStage("uploading");
      await client.upload(intent.upload_url, file, "application/zip", onProgress);
      onStage("finalizing");
      return await finalizeUpload(client, projectId, intent.id);
    },
    // The upload creates a source asset before it stores anything, so the asset list is re-read too: otherwise the
    // panel above still says there are no assets after a successful upload.
    onSuccess: () =>
      Promise.all([
        qc.invalidateQueries({ queryKey: artifactKeys(account_id, projectId) }),
        qc.invalidateQueries({ queryKey: assetKeys(account_id, projectId) }),
      ]),
  });
}
