import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";
import { pageQuery, type PageQuery } from "../../../shared/api/pagination";

/** The override's request and answer are in the OpenAPI document, so both come from the generated types. */
export type OverrideBody = components["schemas"]["OverrideIn"];
export type OverrideResult = components["schemas"]["OverrideOut"];
/** The owner's decision on a finding, and the body that sets one. Both are declared in the contract (ADR-051). */
export type Disposition = components["schemas"]["DispositionOut"];
export type DispositionBody = components["schemas"]["DispositionIn"];
/** The four states a decision may be set to, as the contract words them. */
export type DecisionState = DispositionBody["state"];
type FindingList = components["schemas"]["FindingListOut"];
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

/**
 * The owner's decision on one finding: open, a false positive, an accepted risk or fixed. It is project-scoped like the
 * override, it needs a reason, and only an accepted risk carries an expiry. The decision in force is what the finding
 * answers with, so an accepted risk past its date comes back as `open` rather than as the row that was written.
 */
export const setDisposition = (c: ApiClient, projectId: string, findingId: string, body: DispositionBody) =>
  c.request<Disposition>("PUT",
    `/v1/projects/${encodeURIComponent(projectId)}/findings/${encodeURIComponent(findingId)}/disposition`, body);
