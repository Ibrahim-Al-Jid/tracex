import { describe, expect, it } from "vitest";
import type { Stage } from "../../../shared/api/client";
import { formatDuration, stageDurationMs } from "./stage-timeline";

const stage = (over: Partial<Stage>): Stage => ({
  stage: "static_analysis", label: "Static analysis", state: "completed", message: null, reason_code: null,
  started_at: null, ended_at: null, ...over,
});

describe("stage durations", () => {
  it("measures a finished stage between the two timestamps the review recorded", () => {
    expect(stageDurationMs(stage({ started_at: "2026-12-03T10:00:00Z", ended_at: "2026-12-03T10:00:12Z" }), "2026-12-03T10:05:00Z")).toBe(12_000);
  });

  it("measures a running stage to the moment of the render, and only a running one", () => {
    const running = stage({ state: "running", started_at: "2026-12-03T10:00:00Z" });
    expect(stageDurationMs(running, "2026-12-03T10:00:04Z")).toBe(4_000);
    // A queued stage has no start, and a completed stage with no end is not measured against the clock.
    expect(stageDurationMs(stage({ state: "queued" }), "2026-12-03T10:00:04Z")).toBeNull();
    expect(stageDurationMs(stage({ started_at: "2026-12-03T10:00:00Z", state: "completed" }), "2026-12-03T10:00:04Z")).toBeNull();
  });

  it("refuses a length it cannot trust", () => {
    expect(stageDurationMs(stage({ started_at: "not a date", ended_at: "2026-12-03T10:00:12Z" }), "2026-12-03T10:05:00Z")).toBeNull();
    expect(stageDurationMs(stage({ started_at: "2026-12-03T10:00:12Z", ended_at: "2026-12-03T10:00:00Z" }), "2026-12-03T10:05:00Z")).toBeNull();
  });

  it("reads a length in the unit that suits it", () => {
    expect(formatDuration(820)).toBe("820ms");
    expect(formatDuration(4_200)).toBe("4.2s");
    expect(formatDuration(12_400)).toBe("12s");
    expect(formatDuration(125_000)).toBe("2m 05s");
    expect(formatDuration(3_840_000)).toBe("1h 04m");
  });
});
