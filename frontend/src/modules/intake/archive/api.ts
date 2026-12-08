import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";
import { pageQuery, type PageQuery } from "../../../shared/api/pagination";

export type Artifact = components["schemas"]["ArtifactOut"];
export type ArtifactList = components["schemas"]["ArtifactListOut"];
export type UploadIntent = components["schemas"]["UploadIntentOut"];
export type FinalizedArtifact = components["schemas"]["FinalizedArtifactOut"];

export const listArtifacts = (c: ApiClient, projectId: string, page: PageQuery = {}, signal?: AbortSignal) =>
  c.get<ArtifactList>(`/v1/projects/${encodeURIComponent(projectId)}/artifacts${pageQuery(page)}`, signal);
/** The files one artifact version was found to hold. `snapshot` null means no review has read the version yet. */
export const getInventory = (c: ApiClient, projectId: string, artifactVersionId: string, page: PageQuery = {}, signal?: AbortSignal) =>
  c.get<components["schemas"]["InventoryOut"]>(`/v1/projects/${encodeURIComponent(projectId)}/artifacts/${encodeURIComponent(artifactVersionId)}/inventory${pageQuery(page)}`, signal);
export const createUploadIntent = (c: ApiClient, projectId: string, body: components["schemas"]["IntentIn"]) =>
  c.request<UploadIntent>("POST", `/v1/projects/${encodeURIComponent(projectId)}/upload-intents`, body);
export const finalizeUpload = (c: ApiClient, projectId: string, intentId: string) =>
  c.request<FinalizedArtifact>("POST", `/v1/projects/${encodeURIComponent(projectId)}/artifacts/finalize`, { intent_id: intentId });
