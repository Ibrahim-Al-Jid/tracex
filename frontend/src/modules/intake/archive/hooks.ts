import { projectKey } from "../../../shared/lib/query-keys";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createSourceAsset } from "../assets/api";
import { assetKeys } from "../assets/hooks";
import { createUploadIntent, finalizeUpload, getInventory, listArtifacts, type FinalizedArtifact } from "./api";
import { useApiClient } from "../../../shared/api/useApiClient";
import { SafeDisplayError } from "../../../shared/utilities/errors";
import { useSession } from "../../authentication";
import { sha256Hex } from "../../../shared/utilities/digest";

export function artifactKeys(account: string, projectId: string) {
  return [...projectKey(account, projectId), "artifacts"] as const;
}

function inventoryKeys(account: string, projectId: string, artifactVersionId: string) {
  return [...projectKey(account, projectId), "inventory", artifactVersionId] as const;
}

/** One artifact version's file inventory, one page at a time, on the cursor the API answers with. */
export function useInventory(projectId: string, artifactVersionId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: inventoryKeys(account_id, projectId, artifactVersionId),
    queryFn: ({ pageParam, signal }) => getInventory(client, projectId, artifactVersionId, { cursor: pageParam }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: projectId !== "" && artifactVersionId !== "",
    retry: false,
  });
}

/**
 * The project's latest snapshot, and the list it is the head of. The route pages oldest first by default, so this used to
 * read every page and reverse the lot to reach the last one; it now asks the route for the other end (`order=newest`)
 * with one row (`limit=1`), which is the same row without walking a project's whole upload history on every load.
 */
export function useArtifacts(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: artifactKeys(account_id, projectId),
    queryFn: async ({ signal }) => {
      const page = await listArtifacts(client, projectId, { order: "newest", limit: 1 }, signal);
      return { items: page.items, next_cursor: null };
    },
  });
}

export type UploadStage = "hashing" | "intent" | "uploading" | "finalizing";

/**
 * The upload flow the API defines: asset -> upload intent (pinned digest and size) -> PUT content -> finalize.
 * Each step is a separate request, so a failure says which step failed instead of "upload failed".
 */
export function useUploadArchive(initialProjectId?: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ file, onStage, onProgress, projectId = initialProjectId }: {
      file: File; onStage: (s: UploadStage) => void; onProgress: (p: number) => void; projectId?: string;
    }): Promise<FinalizedArtifact> => {
      if (!projectId) throw new SafeDisplayError("Choose a project before uploading.");
      const signal = client.sessionSignal;
      onStage("hashing");
      const digest = await sha256Hex(file);
      signal.throwIfAborted();
      onStage("intent");
      const identifier = file.name.replace(/[^A-Za-z0-9._ /-]/g, "_").slice(0, 200) || "upload.zip";
      const assetId = await createSourceAsset(client, projectId, identifier);
      signal.throwIfAborted();
      const intent = await createUploadIntent(client, projectId, { asset_id: assetId, expected_size: file.size, expected_digest: digest });
      signal.throwIfAborted();
      onStage("uploading");
      await client.upload(intent.upload_url, file, "application/zip", onProgress);
      signal.throwIfAborted();
      onStage("finalizing");
      return await finalizeUpload(client, projectId, intent.id);
    },
    // The upload creates a source asset before it stores anything, so the asset list is re-read too: otherwise the
    // panel above still says there are no assets after a successful upload.
    onSuccess: (_, { projectId = initialProjectId }) =>
      Promise.all([
        qc.invalidateQueries({ queryKey: artifactKeys(account_id, projectId ?? "") }),
        qc.invalidateQueries({ queryKey: assetKeys(account_id, projectId ?? "") }),
      ]),
  });
}
