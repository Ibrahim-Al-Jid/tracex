import { readEveryPage } from "../../../shared/api/pagination";
import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";

export type ArtifactLink = components["schemas"]["LinkOut"];
export type LinkBody = {
  left_artifact_version_id: string;
  right_artifact_version_id: string;
  left_digest: string;
  right_digest: string;
};

export const listLinks = (c: ApiClient, projectId: string, cursor?: string | null, signal?: AbortSignal) =>
  c.get<components["schemas"]["LinkListOut"]>(
    `/v1/projects/${encodeURIComponent(projectId)}/artifact-links${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
    signal,
  );

/** Record that one version refers to another. The answer is the verdict the stored digests gave, not a wish. */
export const createLink = (c: ApiClient, projectId: string, body: LinkBody) =>
  c.request<ArtifactLink>("POST", `/v1/projects/${encodeURIComponent(projectId)}/artifact-links`, body);

export async function readEveryLink(client: ApiClient, projectId: string): Promise<ArtifactLink[]> {
  return readEveryPage((cursor) => listLinks(client, projectId, cursor, client.sessionSignal));
}
