import { ApiError } from "./errors";

/** Only the TraceX origin can receive authenticated transport requests, including server-provided upload URLs. */
export function assertSameOrigin(path: string): void {
  const origin = window.location.origin;
  try {
    const target = new URL(path, window.location.href);
    if (target.protocol === window.location.protocol && target.origin === origin && !target.username && !target.password) return;
  } catch {
    // Treat malformed and cross-origin destinations as the same local error.
  }
  throw new ApiError(0, "invalid_request_url", "The request destination is invalid.", null, false);
}
