import { saveDocument } from "../../../shared/api/download";
import { SafeDisplayError } from "../../../shared/utilities/errors";
import type { ApiClient } from "../../../shared/api/client";

export interface EvidenceEntry { id: string; locator: Record<string, unknown>; content_digest: string; source_kind: string }
/**
 * The code block the report stored for a finding. This stands in for a contract the OpenAPI document does not yet
 * declare: the report body carries these fields, the document declares no report schema at all, so the shape is written
 * here by hand and moves into the generated types when the schema is declared.
 */
export interface ReportSnippet {
  path: string;
  start_line: number;
  end_line: number;
  digest: string;
  masked_lines: number;
  /** The proof the block carries: `digest_verified` when its bytes hashed to what the scan recorded. */
  verification: string;
  lines: { number: number; text: string; offending: boolean }[];
}
export interface ReportFinding {
  finding_id: string;
  fingerprint: string;
  weakness_id: string;
  validation_state: string;
  locator: Record<string, unknown>;
  evidence_digest: string;
  merged_observations: number;
  severity: string;
  confidence: string;
  priority: string;
  occurrence_id: string;
  needs_review: boolean;
  lifecycle: string;
  evidence: EvidenceEntry[];
  suggested_resolution: string | null;
  /** The block the report kept for this finding, or null, with `snippet_status` saying why there is none. */
  snippet?: ReportSnippet | null;
  snippet_status?: string;
}
export interface CoverageRecord { check_id: string; state: string; reason: string | null; eligible_count: number; reviewed_count: number }
/** The names the review was scanned under, recorded at publish so a later rename cannot rewrite a report. */
export interface ReportProject { id: string; name: string }
export interface ReportAsset { id: string; identifier: string }
/** The run manifest the report was produced with: schema, classifier, versions, budgets and the limits digest. */
export interface ReportManifest {
  id: string;
  schema_version: string;
  classifier_version: string;
  versions: Record<string, string>;
  budgets: Record<string, number>;
  config_digest: string;
}
/**
 * A static answer that stood in for model judgment (D4): the unit whose model was unreachable, the public reason code,
 * the fixed message a reader is shown, and what the failed request cost. `degraded` is true on every one the engine
 * records, and the review is not a full model review when the list is not empty.
 */
export interface ReportFallback {
  unit: string;
  reason: string;
  message: string;
  degraded: boolean;
  model_calls: number;
  charged_tokens: number;
}
/** A finding of an earlier review that this review did not observe. */
export interface ReportNotObservedFinding {
  finding_id: string;
  fingerprint: string;
  weakness_id: string;
  path: string;
}
/** A finding of an earlier review that could not be compared with this one, and the reason it could not. */
export interface ReportNotComparableFinding extends ReportNotObservedFinding {
  reason: string;
}
/**
 * This review against the one before it. `not_observed` and `not_comparable` are the findings that were in the earlier
 * review and are not accounted for here, which is what a reader needs to see rather than a single number.
 */
export interface ReportComparison {
  previous_run_id: string | null;
  new: number;
  persisting: number;
  reopened: number;
  not_observed: ReportNotObservedFinding[];
  not_comparable: ReportNotComparableFinding[];
}
export interface TracexReport {
  schema_version: string;
  run_id: string;
  scan_id: string;
  status: string;
  generated_at: string;
  snapshot_digest: string;
  /**
   * The artifact version this review read, written at publish from the version the attempt actually opened. Reports
   * published before the field existed do not carry it, so it is optional and the screens say so rather than guess one
   * from the digest: two uploads can normalize to the same digest.
   */
  artifact_version_id?: string | null;
  scopes: { scope_id: string; asset_id: string; perspective: string }[];
  findings: ReportFinding[];
  coverage: { counts: Record<string, number>; records: CoverageRecord[] };
  not_applicable: { check_id: string; reason: string | null }[];
  /** A path the snapshot left out, with the stable reason code (e.g. `nested_archive_not_opened`). */
  exclusions: { path: string; reason: string }[];
  comparison: ReportComparison;
  limitations: string[];
  partial: boolean;
  code_index: Record<string, unknown>;
  /** The names this review was scanned under. Absent from reports published before the field existed. */
  project?: ReportProject;
  asset?: ReportAsset;
  /** The run manifest, or null when the run recorded none. */
  manifest?: ReportManifest | null;
  /**
   * The static answers that stood in for model judgment. An empty or absent list is a review that ran as configured;
   * anything in it is a review the reader has to read as degraded, which is why the screen says so above the findings.
   */
  fallbacks?: ReportFallback[];
  /** Present when a model connection was pinned to the scan. */
  model?: { provider: string; models: string[]; calls: number; charged_tokens: number; stopped: boolean };
}
export const getReport = (c: ApiClient, projectId: string, scanId: string, signal?: AbortSignal) =>
  c.get<TracexReport>(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/report`, signal);

/** Download the JSON export for this review through the same session-scoped transport. */
export async function exportReport(client: ApiClient, projectId: string, scanId: string): Promise<void> {
  const blob = await client.getDocument(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/export`);
  saveDocument(blob, `tracex-${scanId.replace(/[^a-zA-Z0-9_-]/g, "_")}.json`);
}

/** The report API renders this PDF from the saved review. */
export async function exportReportPdf(client: ApiClient, projectId: string, scanId: string): Promise<void> {
  const blob = await client.getDocument(
    `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/report.pdf`,
    "application/pdf",
  );
  if (blob.type.split(";", 1)[0] !== "application/pdf") {
    // Said as a sentence, because the screen prints an Error's own message now rather than a generic line.
    throw new SafeDisplayError("The server answered with something that is not a PDF.");
  }
  saveDocument(blob, `tracex-${scanId.replace(/[^a-zA-Z0-9_-]/g, "_")}.pdf`);
}
