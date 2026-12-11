import type { components } from "../../generated/schema";
import type { ApiClient } from "../../shared/api/client";
import { ApiError } from "../../shared/api/errors";

export type ConnectionBody = components["schemas"]["ConnectionIn"];
type ConnectionVerification = components["schemas"]["ConnectionVerification"];
export type RotateConnectionBody = components["schemas"]["RotateIn"];
type ConnectionStatus = ConnectionVerification["status"];
// ConnectionOut.state is an open string. Keep the verification result's fixed status vocabulary in the UI.
type ModelConnection = Pick<components["schemas"]["ConnectionOut"], "id" | "provider" | "created_at"> & {
  status: ConnectionStatus;
  error_code?: ConnectionVerification["error_code"];
  message?: string;
};

export const listConnections = (c: ApiClient, signal?: AbortSignal) => c.get<{ items: ModelConnection[] }>("/v1/model-connections", signal);

/**
 * The provider ids this deployment accepts, read from the catalogue the gateway dispatches to. The form offers these and
 * nothing else: a free-text provider lets someone name one nothing serves, and the connection is created and then fails.
 */
export const listModelProviders = (c: ApiClient, signal?: AbortSignal) => c.get<{ items: string[] }>("/v1/model-connections/providers", signal);
type VerificationHistory = components["schemas"]["VerificationHistoryOut"];
/**
 * What every verification of this connection did, newest first. A connection that stops working is the question this
 * answers: the same route, a different key, and the error the provider gave at the time.
 */
export const listConnectionHistory = (c: ApiClient, id: string, signal?: AbortSignal) =>
  c.get<VerificationHistory>(`/v1/model-connections/${encodeURIComponent(id)}/history`, signal);
export const listConnectionModels = (c: ApiClient, id: string, signal?: AbortSignal) =>
  c.get<components["schemas"]["ModelListOut"]>(`/v1/model-connections/${encodeURIComponent(id)}/models`, signal);
/** A credential request may fail with a provider or proxy message. Keep the HTTP outcome and a safe reference. */
async function credentialRequest<T>(request: Promise<T>, fallback: string): Promise<T> {
  try {
    return await request;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    const unsupported = error.status === 422 && ["Unsupported provider.", "This provider is not supported."].includes(error.message);
    const reference = error.requestId && /^[a-zA-Z0-9_-]{1,80}$/.test(error.requestId) ? error.requestId : null;
    throw new ApiError(error.status, "model_credential_request_failed", unsupported ? "This provider is not supported." : fallback, reference, error.retryable);
  }
}

export const createConnection = (c: ApiClient, body: ConnectionBody) =>
  credentialRequest(c.request<ModelConnection>("POST", "/v1/model-connections", body), "The model connection could not be saved. Check the provider and key, then try again.");
export const verifyConnection = (c: ApiClient, id: string) =>
  credentialRequest(c.request<ConnectionVerification>("POST", `/v1/model-connections/${encodeURIComponent(id)}/verify`), "The model connection could not be verified. Try again.");
export const rotateConnection = (c: ApiClient, id: string, body: RotateConnectionBody) =>
  credentialRequest(c.request<ModelConnection>("POST", `/v1/model-connections/${encodeURIComponent(id)}/rotate`, body), "The replacement key could not be saved. Try again.");
export const revokeConnection = (c: ApiClient, id: string) => c.request<void>("DELETE", `/v1/model-connections/${encodeURIComponent(id)}`);
