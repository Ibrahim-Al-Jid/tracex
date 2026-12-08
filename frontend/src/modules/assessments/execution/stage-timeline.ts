import type { Stage } from "../../../shared/api/client";

/**
 * How long a stage took, from what the review recorded rather than from a clock in the browser. A stage that has not
 * started has no length; one that is running is measured to `asOf`, which is the moment of the render that came from
 * the status poll, so the number moves when the poll does and never invents a duration for a stage the API says is
 * waiting.
 */
export function stageDurationMs(stage: Stage, asOf: string): number | null {
  if (stage.started_at === null) return null;
  const start = Date.parse(stage.started_at);
  if (Number.isNaN(start)) return null;
  const end = Date.parse(stage.ended_at ?? (stage.state === "running" ? asOf : ""));
  if (Number.isNaN(end) || end < start) return null;
  return end - start;
}

/** A length a reader can compare at a glance: 820ms, 4.2s, 12s, 2m 05s, 1h 04m. */
export function formatDuration(ms: number): string {
  if (ms < 1000) return `${Math.max(0, Math.round(ms))}ms`;
  const seconds = ms / 1000;
  if (seconds < 10) return `${seconds.toFixed(1)}s`;
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${String(Math.round(seconds % 60)).padStart(2, "0")}s`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}
