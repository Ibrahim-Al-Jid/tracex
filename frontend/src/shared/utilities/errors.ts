import { ApiError } from "../api/errors";

export function describeError(e: unknown): string {
  return e instanceof ApiError ? `${e.message} (ref ${e.requestId ?? "n/a"})` : "Something went wrong.";
}
