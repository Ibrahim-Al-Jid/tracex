/** Minimal API client: same-origin, CSRF header on mutations, structured errors. No tokens are kept in storage. */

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

export class ApiClient {
  private csrf: string | null = null;

  constructor(private readonly fetchImpl: typeof fetch = (...a) => fetch(...a)) {}

  private async ensureCsrf(): Promise<string> {
    if (this.csrf === null) {
      const session = await this.request<{ csrf_token: string }>("GET", "/api/session");
      this.csrf = session.csrf_token;
    }
    return this.csrf;
  }

  async request<T>(method: string, path: string, body?: unknown, extraHeaders: Record<string, string> = {}): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
    if (!SAFE.has(method)) headers["X-CSRF-Token"] = await this.ensureCsrf();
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

export interface Project { id: string; name: string; state: string; created_at: string }
export interface ProjectList { items: Project[]; limit: number; offset: number }

export const listProjects = (c: ApiClient) => c.request<ProjectList>("GET", "/api/projects");
export const createProject = (c: ApiClient, name: string) => c.request<Project>("POST", "/api/projects", { name });
