import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";
import { pageQuery, type PageQuery } from "../../../shared/api/pagination";

export type EvidenceList = components["schemas"]["EvidenceListOut"];
export type Evidence = components["schemas"]["EvidenceOut"];
/** Every evidence row the review stored: locators and digests. The snippet is in the report body, not here. */
export const listEvidence = (c: ApiClient, projectId: string, scanId: string, page: PageQuery = {}, signal?: AbortSignal) =>
  c.get<EvidenceList>(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/evidence${pageQuery(page)}`, signal);

export const getEvidence = (c: ApiClient, projectId: string, scanId: string, evidenceId: string, signal?: AbortSignal) =>
  c.get<Evidence>(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/evidence/${encodeURIComponent(evidenceId)}`, signal);
