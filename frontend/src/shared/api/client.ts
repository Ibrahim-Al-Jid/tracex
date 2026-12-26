import { ApiError } from "./errors";
import { assertSameOrigin } from "./origin";
import { filenameFromDisposition } from "./download";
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
  /** The request for that token while it is in flight, so concurrent mutations share one call. */
  private csrfPending: Promise<string> | null = null;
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
    this.csrfPending = null;
    this.session.abort();
    this.session = new AbortController();
  }

  private async ensureCsrf(signal?: AbortSignal): Promise<string> {
    if (this.csrf !== null) return this.csrf;
    // The in-flight request is cached, not only the token it returns: two mutations that start together on a cold
    // client would otherwise both ask /v1/session. A failed request clears the cache so the next caller tries again.
    this.csrfPending ??= this.loadCsrf(this, signal).then((token) => {
      this.csrf = token;
      return token;
    }).finally(() => {
      this.csrfPending = null;
    });
    const token = await this.csrfPending;
    signal?.throwIfAborted();
    return token;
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
      // A connection that drops during a large upload is worth one more attempt, and the same key makes it the same
      // intent: the content route replays a completed put for that key and the intent stays open on a transport
      // failure. Only a transport failure retries - a status the server chose is an answer, not a lost packet - and
      // the progress readout starts again from the retry's own bytes rather than adding the two attempts together.
      if (error instanceof ApiError && error.status === 0) {
        await putUpload(path, body, contentType, csrf, key, signal, onProgress);
        signal.throwIfAborted();
        return;
      }
      throw error;
    }
  }

  /**
   * A document sent as the body itself rather than as a field of an envelope, with the answer parsed as JSON.
   *
   * `request` cannot carry this: it `JSON.stringify`s whatever it is given, so a document posted through it arrives as a
   * re-serialised parse and the digest the server answers with is the digest of different bytes than the file's.
   * `upload` keeps the bytes but answers nothing, so it cannot hand back the record the route returns. This path keeps
   * the caller's Blob exactly as read, and keeps the same CSRF and Idempotency-Key discipline as every other mutation:
   * one key for the intent, sent again by the one retry, so a repeat the server cannot tell from the first is replayed
   * rather than stored twice (ADR-026).
   */
  async postDocument<T>(path: string, body: Blob, contentType = "application/json"): Promise<T> {
    assertSameOrigin(path);
    const signal = this.sessionSignal;
    signal.throwIfAborted();
    const headers: Record<string, string> = {
      Accept: "application/json",
      "Content-Type": contentType,
      "X-CSRF-Token": await this.ensureCsrf(signal),
      "Idempotency-Key": newIdempotencyKey(),
    };
    const send = () => this.fetchImpl(path, {
      method: "POST", headers, signal, credentials: "same-origin", redirect: "error", body,
    });

    let res: Response;
    let payload: unknown;
    for (let attempt = 1; ; attempt += 1) {
      const retry = attempt === 1;
      try {
        res = await send();
      } catch (error) {
        signal.throwIfAborted();
        // The connection dropped before an answer arrived: the first attempt may have landed, so the retry carries its
        // key. A refusal the server did answer, such as a 409 or a 422, is final and is not sent again.
        if (retry) continue;
        throw error;
      }
      signal.throwIfAborted();
      payload = await res.json().catch(() => null);
      signal.throwIfAborted();
      if (retry && res.status === 503 && (payload as Record<string, unknown> | null)?.retryable === true) continue;
      break;
    }
    if (!res.ok) {
      if (res.status === 401) this.csrf = null;
      // The refusal keeps the server's own code, message and request id, because 409, 413 and 422 are the answers this
      // screen has to show and a generic line would hide which one it was.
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

  get<T>(path: string, signal?: AbortSignal): Promise<T> {
    return this.request<T>("GET", path, undefined, {}, false, signal);
  }

  /**
   * A document read, with the name the route asked the browser to save it under. The download header is optional in the
   * contract, so a route that sends none is not a failure: the name is null and the caller names the file itself.
   */
  async getDocumentWithName(path: string, accept = "application/json"): Promise<{ blob: Blob; filename: string | null }> {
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
    return { blob, filename: filenameFromDisposition(res.headers.get("Content-Disposition")) };
  }

  async getDocument(path: string, accept = "application/json"): Promise<Blob> {
    return (await this.getDocumentWithName(path, accept)).blob;
  }

  /** `anonymous` requests (sign in, register, reset) have no session and so no CSRF token; the browser sends Origin. */
  /**
   * `idempotencyKey` belongs to the intent, not to the attempt: a caller that may send the same intent again passes
   * the key it used the first time, so the API can answer with what it already did instead of doing it twice.
   *
   * A mutation is sent once more when the first attempt could not be known to have failed: the connection dropped
   * before an answer arrived, or the server said it was busy and that a retry would help. The retry reuses the key of
   * the attempt it is repeating, so the server replays the first result instead of writing a second one (ADR-026). A
   * refusal the server did answer, such as a 409 or a 422, is final and is not sent again.
   */
  async request<T>(method: string, path: string, body?: unknown, extraHeaders: Record<string, string> = {}, anonymous = false, callerSignal?: AbortSignal, idempotencyKey?: string): Promise<T> {
    assertSameOrigin(path);
    const signal = callerSignal ? AbortSignal.any([callerSignal, this.sessionSignal]) : this.sessionSignal;
    signal.throwIfAborted();
    const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
    const keyed = !SAFE.has(method) && !anonymous;
    if (keyed) {
      headers["X-CSRF-Token"] = await this.ensureCsrf(signal);
      // One key for the logical operation: the attempt below and its one retry send the same string.
      headers["Idempotency-Key"] = idempotencyKey ?? newIdempotencyKey();
    }
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const send = () => this.fetchImpl(path, {
      method, headers, signal, credentials: "same-origin", redirect: "error", body: body === undefined ? undefined : JSON.stringify(body),
    });

    let res: Response;
    let payload: unknown;
    for (let attempt = 1; ; attempt += 1) {
      const retry = attempt === 1 && keyed;
      try {
        res = await send();
      } catch (error) {
        signal.throwIfAborted();
        // The connection dropped before an answer: the first attempt may have landed, so the retry carries its key.
        if (retry) continue;
        throw error;
      }
      signal.throwIfAborted();
      if (res.status === 204) return undefined as T;
      payload = await res.json().catch(() => null);
      signal.throwIfAborted();
      // The one refusal that asks for the same request again: the service was busy, and it says so.
      if (retry && res.status === 503 && (payload as Record<string, unknown> | null)?.retryable === true) continue;
      break;
    }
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
