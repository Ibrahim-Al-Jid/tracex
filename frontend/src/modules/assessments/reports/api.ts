import { saveDocument } from "../../../shared/api/download";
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
  comparison: Record<string, unknown>;
  limitations: string[];
  partial: boolean;
  code_index: Record<string, unknown>;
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
  if (blob.type.split(";", 1)[0] !== "application/pdf") throw new Error("invalid_pdf_response");
  saveDocument(blob, `tracex-${scanId.replace(/[^a-zA-Z0-9_-]/g, "_")}.pdf`);
}
