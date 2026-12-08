import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";
import { pageQuery, type PageQuery } from "../../../shared/api/pagination";

/** The override's request and answer are in the OpenAPI document, so both come from the generated types. */
export type OverrideBody = components["schemas"]["OverrideIn"];
export type OverrideResult = components["schemas"]["OverrideOut"];
export type FindingList = components["schemas"]["FindingListOut"];
export type Finding = components["schemas"]["FindingOut"];
/** One review's findings, cursor-paginated; `scan_state` says whether that review has finished. */
export const listFindings = (c: ApiClient, projectId: string, scanId: string, page: PageQuery = {}, signal?: AbortSignal) =>
  c.get<FindingList>(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/findings${pageQuery(page)}`, signal);

export const getFinding = (c: ApiClient, projectId: string, scanId: string, findingId: string, signal?: AbortSignal) =>
  c.get<Finding>(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/findings/${encodeURIComponent(findingId)}`, signal);

/**
 * A person's priority for one finding, replacing the one the review recorded. It is project-scoped, not review-scoped:
 * the override outlives the review that raised the finding, and the reason travels with it.
 */
export const overrideFinding = (c: ApiClient, projectId: string, findingId: string, body: OverrideBody) =>
  c.request<OverrideResult>("PUT",
    `/v1/projects/${encodeURIComponent(projectId)}/findings/${encodeURIComponent(findingId)}/override`, body);
