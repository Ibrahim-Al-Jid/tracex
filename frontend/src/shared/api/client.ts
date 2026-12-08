import { ApiError } from "./errors";
import { assertSameOrigin } from "./origin";
import { putUpload } from "./upload";

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

/** A fresh key per mutation: the API replays the first result if the same key arrives twice (ADR-026). */
export function newIdempotencyKey(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export class ApiClient {
  private csrf: string | null = null;
  private session = new AbortController();

  get sessionSignal(): AbortSignal {
    return this.session.signal;
  }

  constructor(
    private readonly fetchImpl: typeof fetch,
    private readonly loadCsrf: (client: ApiClient, signal?: AbortSignal) => Promise<string>,
  ) {}

  /** Forget the cached CSRF token (logout, identity switch). */
  reset(): void {
    this.csrf = null;
    this.session.abort();
    this.session = new AbortController();
  }

  private async ensureCsrf(signal?: AbortSignal): Promise<string> {
    if (this.csrf === null) {
      const token = await this.loadCsrf(this, signal);
      signal?.throwIfAborted();
      this.csrf = token;
    }
    return this.csrf;
  }

  /**
   * Binary upload with progress. fetch() cannot report upload progress, so this one path uses XHR.
   * Same CSRF header and Idempotency-Key discipline as every other mutation.
   */
  async upload(path: string, body: Blob, contentType: string, onProgress?: (percent: number) => void): Promise<void> {
    assertSameOrigin(path);
    const signal = this.sessionSignal;
    const csrf = await this.ensureCsrf(signal);
    const key = newIdempotencyKey();
    try {
      await putUpload(path, body, contentType, csrf, key, signal, onProgress);
      signal.throwIfAborted();
    } catch (error) {
      signal.throwIfAborted();
      if (error instanceof ApiError && error.status === 401) this.csrf = null;
      throw error;
    }
  }

  get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return this.request<T>("GET", path, undefined, {}, false, signal);
  }

  async getDocument(path: string, accept = "application/json"): Promise<Blob> {
    assertSameOrigin(path);
    const signal = this.sessionSignal;
    const res = await this.fetchImpl(path, { credentials: "same-origin", redirect: "error", headers: { Accept: accept }, signal });
    signal.throwIfAborted();
    if (!res.ok) {
      if (res.status === 401) this.csrf = null;
      // The failure body is the API's own error shape even on a binary route, so the screen keeps the server's code,
      // message and request id instead of a generic line that hides all three.
      const payload: unknown = await res.json().catch(() => null);
      const p = (payload ?? {}) as Record<string, unknown>;
      throw new ApiError(
        res.status,
        typeof p.code === "string" ? p.code : "export_failed",
        typeof p.message === "string" ? p.message : "The report could not be downloaded.",
        typeof p.request_id === "string" ? p.request_id : res.headers.get("X-Request-Id"),
        p.retryable === true,
      );
    }
    const blob = await res.blob();
    signal.throwIfAborted();
    return blob;
  }

  /** `anonymous` requests (sign in, register, reset) have no session and so no CSRF token; the browser sends Origin. */
  /**
   * `idempotencyKey` belongs to the intent, not to the attempt: a caller that may send the same intent again passes
   * the key it used the first time, so the API can answer with what it already did instead of doing it twice.
   */
  async request<T>(method: string, path: string, body?: unknown, extraHeaders: Record<string, string> = {}, anonymous = false, callerSignal?: AbortSignal, idempotencyKey?: string): Promise<T> {
    assertSameOrigin(path);
    const signal = callerSignal ? AbortSignal.any([callerSignal, this.sessionSignal]) : this.sessionSignal;
    signal.throwIfAborted();
    const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
    if (!SAFE.has(method) && !anonymous) {
      headers["X-CSRF-Token"] = await this.ensureCsrf(signal);
      headers["Idempotency-Key"] = idempotencyKey ?? newIdempotencyKey();
    }
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await this.fetchImpl(path, {
      method, headers, signal, credentials: "same-origin", redirect: "error", body: body === undefined ? undefined : JSON.stringify(body),
    });
    signal.throwIfAborted();
    if (res.status === 204) return undefined as T;
    const payload: unknown = await res.json().catch(() => null);
    signal.throwIfAborted();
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
