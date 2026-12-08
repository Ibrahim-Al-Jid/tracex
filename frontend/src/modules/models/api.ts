import type { components } from "../../generated/schema";
import type { ApiClient } from "../../shared/api/client";

export type ConnectionBody = components["schemas"]["ConnectionIn"];
export type ConnectionVerification = components["schemas"]["ConnectionVerification"];
export type RotateConnectionBody = components["schemas"]["RotateIn"];
export type ConnectionStatus = ConnectionVerification["status"];
// ConnectionOut.state is an open string. Keep the verification result's fixed status vocabulary in the UI.
export type ModelConnection = Pick<components["schemas"]["ConnectionOut"], "id" | "provider" | "created_at"> & {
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
export const listConnectionModels = (c: ApiClient, id: string, signal?: AbortSignal) =>
  c.get<components["schemas"]["ModelListOut"]>(`/v1/model-connections/${encodeURIComponent(id)}/models`, signal);
export const createConnection = (c: ApiClient, body: ConnectionBody) => c.request<ModelConnection>("POST", "/v1/model-connections", body);
export const verifyConnection = (c: ApiClient, id: string) =>
  c.request<ConnectionVerification>("POST", `/v1/model-connections/${encodeURIComponent(id)}/verify`);
export const rotateConnection = (c: ApiClient, id: string, body: RotateConnectionBody) =>
  c.request<ModelConnection>("POST", `/v1/model-connections/${encodeURIComponent(id)}/rotate`, body);
export const revokeConnection = (c: ApiClient, id: string) => c.request<void>("DELETE", `/v1/model-connections/${encodeURIComponent(id)}`);
