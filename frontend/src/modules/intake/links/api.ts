import { readEveryPage } from "../../../shared/api/pagination";
import type { components, operations } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";

export type ArtifactLink = components["schemas"]["LinkOut"];
/** A row of the link list, taken from the list operation's own answer rather than from the component beside it: the
 *  two are the same shape today, and deriving it here is what keeps them the same if the operation's answer changes. */
type LinkListPage =
  operations["list_links_v1_projects__project_id__artifact_links_get"]["responses"][200]["content"]["application/json"];
export type ArtifactLinkRow = LinkListPage["items"][number];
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

export async function readEveryLink(client: ApiClient, projectId: string): Promise<ArtifactLinkRow[]> {
  // `next_cursor` is optional in the published contract and required by the reader, so the page is normalised here
  // rather than the reader being told a page might not say where it ends.
  return readEveryPage<ArtifactLinkRow>(async (cursor) => {
    const page = await listLinks(client, projectId, cursor, client.sessionSignal);
    return { items: page.items, next_cursor: page.next_cursor ?? null };
  });
}
