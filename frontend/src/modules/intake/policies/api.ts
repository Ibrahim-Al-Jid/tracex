import type { components } from "../../../generated/schema";
// The asset type is the one the assets module already names: a second `Asset` here would collide with it at the
// module's public surface, and the two are the same shape by construction.
import { listAssets, type Asset } from "../assets/api";
import { readEveryPage } from "../../../shared/api/pagination";
import type { ApiClient } from "../../../shared/api/client";

export type PolicyVersion = components["schemas"]["PolicyListItem"];
export type StoredPolicy = components["schemas"]["PolicyOut"];

const policies = (projectId: string, assetId: string) =>
  `/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}/policies`;

/** The label names the version and travels in the query, as the create route declares it. */
export const storePolicy = (client: ApiClient, projectId: string, assetId: string, label: string, document: Blob) =>
  client.postDocument<StoredPolicy>(`${policies(projectId, assetId)}?label=${encodeURIComponent(label)}`, document,
    "application/octet-stream");

export const listPolicies = (client: ApiClient, projectId: string, assetId: string, cursor?: string | null,
                             signal?: AbortSignal) =>
  client.get<components["schemas"]["PolicyListOut"]>(
    `${policies(projectId, assetId)}${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`, signal);

/**
 * The asset the policy screen works against, found by identifier in the project's asset list.
 *
 * The policy flow owns its asset: the screen creates one of kind `policy` when the project has none for this policy
 * name, rather than asking the reader to go and create one on another screen first. That is the same shape 3-F01 uses
 * for the openapi asset, and it is why the generic asset screen never has to offer the `policy` kind.
 */
export async function findPolicyAsset(client: ApiClient, projectId: string, identifier: string): Promise<Asset | null> {
  const signal = client.sessionSignal;
  const assets = await readEveryPage((cursor) => listAssets(client, projectId, cursor, signal));
  return assets.find((asset) => asset.kind === "policy" && asset.identifier === identifier) ?? null;
}

export const createPolicyAsset = (client: ApiClient, projectId: string, identifier: string) =>
  client.request<Asset>("POST", `/v1/projects/${encodeURIComponent(projectId)}/assets`,
    { identifier, kind: "policy" });
