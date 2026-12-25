/**
 * The report bodies the browser specs answer by interception, in one place and typed as the contract's own report.
 *
 * A spec that fulfils `.../report` is showing the screen a body instead of the server's answer, so a body the contract
 * does not describe is a browser test proving a screen against a report the API cannot send (1-F04). Two things follow.
 * The bodies live here rather than inline in each spec, because two copies drift the first time one is edited, and this
 * file is under `src`, which is what `npm run typecheck` covers - the e2e tree is not in the tsconfig's include, so a
 * type written beside a spec is checked by nothing. It sits under `src/testing`, which the coverage config excludes,
 * because no unit test runs it: the browser specs import it.
 *
 * The comparison keys are the five the contract requires, with nothing compared. An empty object would be a body the
 * projection never produces.
 */
import type { components } from "../generated/schema";

type Report = components["schemas"]["TracexReport"];

/** One finished review with one finding needing review: what the findings screen reads. */
export const reportWithFinding: Report = {
  schema_version: "report-1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-03T10:20:00Z",
  snapshot_digest: "a".repeat(64), scopes: [], partial: false, exclusions: [],
  comparison: { new: 0, persisting: 0, reopened: 0, not_observed: [], not_comparable: [] },
  code_index: {}, limitations: [],
  coverage: {
    counts: { executed: 1, skipped: 0 },
    records: [{ check_id: "CAP-WK-014-session-cookie-httponly", state: "executed", reason: null, eligible_count: 1, reviewed_count: 1 }],
  },
  not_applicable: [],
  findings: [
    {
      finding_id: "f1", fingerprint: "fp1", weakness_id: "WK-014", validation_state: "needs_review",
      locator: { path: "server.js", start_line: 6, end_line: 6 }, evidence_digest: "c".repeat(64), merged_observations: 1,
      severity: "high", confidence: "medium", priority: "P1", occurrence_id: "o1", needs_review: true, lifecycle: "new",
      suggested_resolution: "Remove httpOnly: false.",
      evidence: [{ id: "e1", locator: { path: "server.js", start_line: 6 }, content_digest: "c".repeat(64), source_kind: "tool_observation" }],
    },
  ],
};

/** One finished review that says which source version it read, and what it reviewed: what the coverage screen reads. */
export const reportWithCoverage: Report = {
  schema_version: "1", run_id: "r1", scan_id: "s1", status: "completed", generated_at: "2026-12-02T10:00:00Z",
  snapshot_digest: "a".repeat(64), artifact_version_id: "ver1", scopes: [], findings: [],
  coverage: {
    counts: { executed: 1, skipped: 1 },
    records: [
      { check_id: "CAP-WK-002-npm-lockfile", state: "executed", reason: null, eligible_count: 2, reviewed_count: 2 },
      { check_id: "CAP-WK-001-express-session", state: "skipped", reason: "no matching file", eligible_count: 0, reviewed_count: 0 },
    ],
  },
  not_applicable: [], exclusions: [],
  comparison: { new: 0, persisting: 0, reopened: 0, not_observed: [], not_comparable: [] },
  limitations: ["No model was used."], partial: false, code_index: {},
};
