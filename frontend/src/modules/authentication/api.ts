import type { components } from "../../generated/schema";
import { ApiClient } from "../../shared/api/client";
import { ApiError } from "../../shared/api/errors";

export type LoginBody = components["schemas"]["LoginIn"];
export type ResetRequestBody = components["schemas"]["ResetRequestIn"];
export type ResetConfirmBody = components["schemas"]["ResetConfirmIn"];
export type RegisterBody = components["schemas"]["RegisterIn"];
/** The session endpoint declares an open object. The backend supplies these session fields. */
export interface Session { account_id: string; csrf_token: string }
const identities = new WeakMap<ApiClient, string>();

export async function getSession(client: ApiClient, signal?: AbortSignal): Promise<Session> {
  try {
    const session = await client.get<Session>("/v1/session", signal);
    const previous = identities.get(client);
    if (previous !== undefined && previous !== session.account_id) client.reset();
    identities.set(client, session.account_id);
    return session;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      identities.delete(client);
      client.reset();
    }
    throw error;
  }
}
export const signIn = (c: ApiClient, body: LoginBody) => {
  identities.delete(c);
  c.reset();
  return c.request<void>("POST", "/auth/login", body, {}, true);
};
export const register = (c: ApiClient, body: RegisterBody) => c.request<{ account_id: string }>("POST", "/auth/register", body, {}, true);
export const requestPasswordReset = (c: ApiClient, email: string) =>
  c.request<{ status: string }>("POST", "/auth/password-reset/request", { email } satisfies ResetRequestBody, {}, true);
/**
 * Sets the password the token names and signs out every session of that account (ADR-021). An unknown, used or expired
 * token answers 400 `invalid_reset_token`; a password the policy refuses answers 422 `weak_password` and spends nothing.
 */
export const confirmPasswordReset = (c: ApiClient, token: string, newPassword: string) =>
  c.request<void>("POST", "/auth/password-reset/confirm",
    { token, new_password: newPassword } satisfies ResetConfirmBody, {}, true);
export const logout = (c: ApiClient) => c.request<void>("POST", "/v1/logout");

export function createApiClient(fetchImpl: typeof fetch = (...args) => fetch(...args)): ApiClient {
  return new ApiClient(fetchImpl, async (client, signal) => (await getSession(client, signal)).csrf_token);
}
