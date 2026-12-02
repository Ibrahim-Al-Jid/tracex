/** API client: same-origin, CSRF header on mutations, structured errors. No tokens are kept in browser storage. */
import type { components } from "../generated/schema";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly requestId: string | null,
    public readonly retryable: boolean,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

/** A fresh key per mutation: the API replays the first result if the same key arrives twice (ADR-026). */
function newIdempotencyKey(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export class ApiClient {
  private csrf: string | null = null;

  constructor(private readonly fetchImpl: typeof fetch = (...a) => fetch(...a)) {}

  /** Forget the cached CSRF token (logout, identity switch). */
  reset(): void {
    this.csrf = null;
  }

  private async ensureCsrf(): Promise<string> {
    if (this.csrf === null) {
      const session = await this.request<Session>("GET", "/v1/session");
      this.csrf = session.csrf_token;
    }
    return this.csrf;
  }

  /** `anonymous` requests (sign in, register, reset) have no session and so no CSRF token; the browser sends Origin. */
  async request<T>(method: string, path: string, body?: unknown, extraHeaders: Record<string, string> = {}, anonymous = false): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
    if (!SAFE.has(method) && !anonymous) {
      headers["X-CSRF-Token"] = await this.ensureCsrf();
      headers["Idempotency-Key"] = newIdempotencyKey();
    }
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await this.fetchImpl(path, {
      method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (res.status === 204) return undefined as T;
    const payload: unknown = await res.json().catch(() => null);
    if (!res.ok) {
      if (res.status === 401) this.csrf = null;
      const p = (payload ?? {}) as Record<string, unknown>;
      throw new ApiError(
        res.status,
        typeof p.code === "string" ? p.code : "unknown_error",
        typeof p.message === "string" ? p.message : "Something went wrong.",
        typeof p.request_id === "string" ? p.request_id : res.headers.get("X-Request-Id"),
        p.retryable === true,
      );
    }
    return payload as T;
  }
}

// Request bodies come from the generated OpenAPI types. Response bodies are not yet declared in the OpenAPI
// document (docs/foundation/known-gaps.md), so their shapes are written here until they are.
export type ProjectBody = components["schemas"]["ProjectIn"];
export type LoginBody = components["schemas"]["LoginIn"];
export type RegisterBody = components["schemas"]["RegisterIn"];
export type ConnectionBody = components["schemas"]["ConnectionIn"];
export type ConnectionVerification = components["schemas"]["ConnectionVerification"];
export type RotateConnectionBody = components["schemas"]["RotateIn"];
export interface Session { account_id: string; csrf_token: string }
export interface Project { id: string; name: string; state: string; created_at: string }
export interface ProjectList { items: Project[]; next_cursor: string | null }
export type ConnectionStatus = ConnectionVerification["status"];
export interface ModelConnection {
  id: string;
  provider: string;
  status: ConnectionStatus;
  created_at: string;
  error_code?: ConnectionVerification["error_code"];
  message?: string;
}

export const getSession = (c: ApiClient) => c.request<Session>("GET", "/v1/session");
export const signIn = (c: ApiClient, body: LoginBody) => {
  c.reset();
  return c.request<void>("POST", "/auth/login", body, {}, true);
};
export const register = (c: ApiClient, body: RegisterBody) => c.request<{ account_id: string }>("POST", "/auth/register", body, {}, true);
export const requestPasswordReset = (c: ApiClient, email: string) =>
  c.request<{ status: string }>("POST", "/auth/password-reset/request", { email }, {}, true);
export const logout = (c: ApiClient) => c.request<void>("POST", "/v1/logout");
export const listProjects = (c: ApiClient) => c.request<ProjectList>("GET", "/v1/projects");
export const getProject = (c: ApiClient, id: string) => c.request<Project>("GET", `/v1/projects/${encodeURIComponent(id)}`);
export const createProject = (c: ApiClient, name: string) => c.request<Project>("POST", "/v1/projects", { name } satisfies ProjectBody);
export const listConnections = (c: ApiClient) => c.request<{ items: ModelConnection[] }>("GET", "/v1/model-connections");
export const createConnection = (c: ApiClient, body: ConnectionBody) => c.request<ModelConnection>("POST", "/v1/model-connections", body);
export const verifyConnection = (c: ApiClient, id: string) =>
  c.request<ConnectionVerification>("POST", `/v1/model-connections/${encodeURIComponent(id)}/verify`);
export const rotateConnection = (c: ApiClient, id: string, body: RotateConnectionBody) =>
  c.request<ModelConnection>("POST", `/v1/model-connections/${encodeURIComponent(id)}/rotate`, body);
export const revokeConnection = (c: ApiClient, id: string) => c.request<void>("DELETE", `/v1/model-connections/${encodeURIComponent(id)}`);
