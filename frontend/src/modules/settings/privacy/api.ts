import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";

/** The account-wide answer a scan reads before it may send source to a model. */
export type CodeSharingBody = components["schemas"]["CodeSharingIn"];
export type CodeSharing = components["schemas"]["CodeSharingOut"];
export const getCodeSharing = (c: ApiClient, signal?: AbortSignal) => c.get<CodeSharing>("/v1/account/code-sharing", signal);
export const setCodeSharing = (c: ApiClient, share: boolean) =>
  c.request<CodeSharing>("PUT", "/v1/account/code-sharing", { share_code_with_models: share } satisfies CodeSharingBody);
