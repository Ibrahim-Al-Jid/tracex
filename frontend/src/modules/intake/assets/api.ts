import { ApiError } from "../../../shared/api/errors";
import { readEveryPage } from "../../../shared/api/pagination";
import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";

export type AssetDeclarationBody = components["schemas"]["AssetDeclarationIn"];
export type Asset = components["schemas"]["AssetOut"];

export const listAssets = (c: ApiClient, projectId: string, cursor?: string | null, signal?: AbortSignal) =>
  c.get<components["schemas"]["AssetListOut"]>(
    `/v1/projects/${encodeURIComponent(projectId)}/assets${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
    signal,
  );
export const createAsset = (c: ApiClient, projectId: string, identifier: string) =>
  c.request<Asset>("POST", `/v1/projects/${encodeURIComponent(projectId)}/assets`, { identifier });
/** The owner's own declaration of how an asset is reached and how important it is (ADR-036); omitted fields keep theirs. */
export const declareAsset = (c: ApiClient, projectId: string, assetId: string, body: AssetDeclarationBody) =>
  c.request<Asset>("PATCH",
    `/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}`, body);

export async function findSourceAsset(client: ApiClient, projectId: string, identifier: string) {
  const signal = client.sessionSignal;
  const assets = await readEveryPage((cursor) => listAssets(client, projectId, cursor, signal));
  return assets.find((asset) => asset.kind === "source" && asset.identifier === identifier)?.id ?? null;
}

export async function createSourceAsset(client: ApiClient, projectId: string, identifier: string) {
  try {
    return (await createAsset(client, projectId, identifier)).id;
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 409) throw error;
    const existing = await findSourceAsset(client, projectId, identifier);
    if (existing === null) throw error;
    return existing;
  }
}
