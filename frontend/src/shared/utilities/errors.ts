import { ApiError } from "../api/errors";

/**
 * What to show a reader for a failure. An API error carries the server's own message and the request id that finds it in
 * the logs; the id is left out when the server gave none rather than printed as "n/a". Any other Error carries the message
 * it was thrown with, which is the only thing that says what went wrong; replacing it with a generic line threw away the
 * one clue a reader or a developer had. The generic line is for a value that is not an Error at all.
 */
export function describeError(e: unknown): string {
  if (e instanceof ApiError) return e.requestId === null ? e.message : `${e.message} (ref ${e.requestId})`;
  if (e instanceof Error && e.message.trim() !== "") return e.message;
  return "Something went wrong.";
}

/**
 * An error whose message was written to be read: a sentence this application chose, not a runtime string. A boundary
 * renders one of these, or an API error, and nothing else - a failed dynamic import reads "Failed to fetch dynamically
 * imported module" and carries the module URL and the host, which is not something to put on a screen.
 */
export class SafeDisplayError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "SafeDisplayError";
  }
}

/**
 * What a boundary may put on the screen, and the reference to show beside it. Anything unknown gets the general line and
 * is logged instead: the details belong in the console and the log, not in front of a reader.
 */
export function describeBoundaryError(e: unknown): { message: string; reference: string | null } {
  if (e instanceof ApiError) return { message: e.message, reference: e.requestId };
  if (e instanceof SafeDisplayError) return { message: e.message, reference: null };
  return { message: "This part of the page could not be shown.", reference: null };
}

/**
 * What a screen may print. The fidelity above belongs to the low-level utility: a browser TypeError's text carries a
 * module path or a host, and that is not something to put in front of a reader. So a screen prints an API error's own
 * message and reference, or a message this application wrote to be read, and generalises anything else.
 */
export function describeDisplayError(e: unknown): string {
  if (e instanceof ApiError) return e.requestId === null ? e.message : `${e.message} (ref ${e.requestId})`;
  if (e instanceof SafeDisplayError) return e.message;
  return "Something went wrong.";
}
