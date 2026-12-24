// Owner 2, E1.2: the contract route, as the contract declares it. The document is the body, not a field of an envelope,
// so it goes out through `postDocument` with the bytes the reader chose rather than through `request`, which would
// re-serialise them and change the digest the answer carries.
import type { components } from "../../../generated/schema";
import { readEveryPage } from "../../../shared/api/pagination";
import type { ApiClient } from "../../../shared/api/client";
import { listAssets, type Asset } from "../assets/api";

/** What a stored contract is, as the route answers it: the bytes are not in the answer, the digest identifies them. */
export type Contract = components["schemas"]["ContractOut"];

/** The label names the version and travels in the query; the key travels in the header and belongs to the request. */
export const contractPath = (projectId: string, assetId: string, label: string) =>
  `/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}/contracts`
  + `?label=${encodeURIComponent(label)}`;

/**
 * Store the OpenAPI document as an artifact version of kind `openapi`. `document` is the file itself: the route keeps
 * the bytes that arrive, so the answer's digest is the digest of this file.
 */
export const storeContract = (client: ApiClient, projectId: string, assetId: string, label: string, document: Blob) =>
  client.postDocument<Contract>(contractPath(projectId, assetId, label), document, "application/json");

/**
 * The asset this screen is for, read from the project's asset list: the contract declares no asset-by-id route, and the
 * list pages, so the whole list is read rather than its first page, or an asset past the first page would read as absent.
 */
export async function findAsset(client: ApiClient, projectId: string, assetId: string): Promise<Asset | null> {
  const signal = client.sessionSignal;
  const assets = await readEveryPage((cursor) => listAssets(client, projectId, cursor, signal));
  return assets.find((asset) => asset.id === assetId) ?? null;
}
