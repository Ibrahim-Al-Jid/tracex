import { ApiError } from "./errors";

/** XHR is the browser transport that reports upload progress. */
export function putUpload(
  path: string,
  body: Blob,
  contentType: string,
  csrf: string,
  key: string,
  signal: AbortSignal,
  onProgress?: (percent: number) => void,
): Promise<void> {
  signal.throwIfAborted();
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", path);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Content-Type", contentType);
    xhr.setRequestHeader("X-CSRF-Token", csrf);
    xhr.setRequestHeader("Idempotency-Key", key);
    const abort = () => xhr.abort();
    signal.addEventListener("abort", abort, { once: true });
    xhr.onloadend = () => signal.removeEventListener("abort", abort);
    xhr.onabort = () => reject(signal.reason);
    xhr.upload.onprogress = (e) => {
      if (onProgress && e.lengthComputable && e.total > 0) onProgress(Math.min(100, Math.round((e.loaded / e.total) * 100)));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) { resolve(); return; }
      let code = "upload_failed";
      let message = "The upload was not accepted.";
      let requestId: string | null = null;
      try {
        const parsed = JSON.parse(xhr.responseText) as { code?: string; message?: string; request_id?: string };
        if (typeof parsed.code === "string") code = parsed.code;
        if (typeof parsed.message === "string") message = parsed.message;
        if (typeof parsed.request_id === "string") requestId = parsed.request_id;
      } catch { /* a non-JSON error body keeps the safe default message */ }
      reject(new ApiError(xhr.status, code, message, requestId, xhr.status >= 500));
    };
    xhr.onerror = () => reject(new ApiError(0, "network_error", "The upload could not reach the server. Check your connection and try again.", null, true));
    xhr.send(body);
  });
}
