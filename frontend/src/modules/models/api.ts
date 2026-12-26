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
/**
 * The sentence this application shows for a credential failure it can explain, keyed by the operation, the status and
 * the code together. All three, because none of them alone names the cause: `unavailable` is the answer to a busy
 * service, a timed-out statement and a store that did not answer, and the same code means something else again on a
 * route whose store failures come back in the body. A pair this map has not proved falls back, which is where a
 * provider's or a proxy's text belongs.
 *
 * It is a `Map` and not an object literal on purpose: `error.code` arrives off the wire, and a plain object answers
 * `constructor` or `__proto__` with an inherited member, so a body naming either would put a function or
 * `[object Object]` on the screen instead of falling back. A `Map` only ever holds the keys written here.
 *
 * Every entry is evidenced on that operation and on no other:
 * - `create` and `rotate` both call `save_key` in `backend/src/tracex/modules/model_connections/service.py`, which
 *   raises `Unavailable` (`unavailable`, 503) when the store does not answer and `SecretStoreRefused`
 *   (`secret_store_denied`, 500) when the store refuses the deployment's access. Both call it before the row is
 *   written, so a refused store means nothing was written and the sentence is allowed to say so.
 * - `unavailable` also covers a busy service, a timed-out statement and a failed audit write, and those say nothing
 *   about whether the row landed, so the sentences for it claim no state.
 * - `verify` has no entry. Its store failures are a status in the verification body, not an `ApiError`, so no pair on
 *   it is evidenced here, and the fallback it already has is the accurate answer for the busy 503 that can still
 *   reach it.
 *
 * The wording is ours, not the server's, and no entry repeats a message from the response.
 */
const CREDENTIAL_FAILURES = new Map<string, string>([
  ["create:503:unavailable", "The server could not save the model key just now. Try again in a moment."],
  [
    "create:500:secret_store_denied",
    "The server could not use its credential store, so the key was not saved. An operator has to fix the store's access before it will work.",
  ],
  ["rotate:503:unavailable", "The server could not save the replacement key just now. Try again in a moment."],
  [
    "rotate:500:secret_store_denied",
    "The server could not use its credential store, so the replacement key was not saved. An operator has to fix the store's access before it will work.",
  ],
]);

type CredentialOperation = "create" | "verify" | "rotate";

/** A credential request may fail with a provider or proxy message. Keep the HTTP outcome and a safe reference. */
async function credentialRequest<T>(request: Promise<T>, fallback: string, operation: CredentialOperation): Promise<T> {
  try {
    return await request;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    const unsupported = error.status === 422 && ["Unsupported provider.", "This provider is not supported."].includes(error.message);
    const reference = error.requestId && /^[a-zA-Z0-9_-]{1,80}$/.test(error.requestId) ? error.requestId : null;
    // The operation, the status and the code together pick the sentence; a pair we have not proved stays on the
    // fallback, and the response's own text is never used whatever it says.
    const message = unsupported
      ? "This provider is not supported."
      : (CREDENTIAL_FAILURES.get(`${operation}:${error.status}:${error.code}`) ?? fallback);
    throw new ApiError(error.status, "model_credential_request_failed", message, reference, error.retryable);
  }
}

export const createConnection = (c: ApiClient, body: ConnectionBody) =>
  credentialRequest(
    c.request<ModelConnection>("POST", "/v1/model-connections", body),
    "The model connection could not be saved. Check the provider and key, then try again.",
    "create",
  );
export const verifyConnection = (c: ApiClient, id: string) =>
  credentialRequest(
    c.request<ConnectionVerification>("POST", `/v1/model-connections/${encodeURIComponent(id)}/verify`),
    "The model connection could not be verified. Try again.",
    "verify",
  );
export const rotateConnection = (c: ApiClient, id: string, body: RotateConnectionBody) =>
  credentialRequest(
    c.request<ModelConnection>("POST", `/v1/model-connections/${encodeURIComponent(id)}/rotate`, body),
    "The replacement key could not be saved. Try again.",
    "rotate",
  );
export const revokeConnection = (c: ApiClient, id: string) => c.request<void>("DELETE", `/v1/model-connections/${encodeURIComponent(id)}`);
