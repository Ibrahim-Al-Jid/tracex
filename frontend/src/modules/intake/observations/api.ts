import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";

export type Observation = components["schemas"]["ObservationListItem"];
export type ObservationBody = components["schemas"]["RecordIn"];

const base = (projectId: string, assetId: string) =>
  `/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}/observations`;

export const listObservations = (c: ApiClient, projectId: string, assetId: string, cursor?: string | null,
                                 signal?: AbortSignal) =>
  c.get<components["schemas"]["ObservationListOut"]>(`${base(projectId, assetId)}${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`, signal);

/** Import records all or none. The key is the client's, one per request, so a retry replays rather than writes twice. */
export const importObservations = (c: ApiClient, projectId: string, assetId: string, records: ObservationBody[]) =>
  c.request<components["schemas"]["ImportOut"]>("POST", base(projectId, assetId), { records });
