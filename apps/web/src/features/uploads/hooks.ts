import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createAsset, createUploadIntent, declareAsset, finalizeUpload, listArtifacts, listAssets, type Asset, type AssetDeclarationBody, type FinalizedArtifact } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";
import { sha256Hex } from "../../lib/digest";

export function artifactKeys(account: string, projectId: string) {
  return ["account", account, "projects", projectId, "artifacts"] as const;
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

export function useArtifacts(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: artifactKeys(account_id, projectId), queryFn: () => listArtifacts(client, projectId) });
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
    onSuccess: () => qc.invalidateQueries({ queryKey: artifactKeys(account_id, projectId) }),
  });
}
