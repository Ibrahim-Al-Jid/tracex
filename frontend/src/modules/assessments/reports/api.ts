import { saveDocument } from "../../../shared/api/download";
import { SafeDisplayError } from "../../../shared/utilities/errors";
import type { ApiClient } from "../../../shared/api/client";
import type { components } from "../../../generated/schema";

/** The schemas the contract declares for the report body, named once so the screens do not repeat the path. */
type Schemas = components["schemas"];

export type EvidenceEntry = Schemas["ReportEvidenceOut"];
export type ReportSnippet = Schemas["ReportSnippetOut"];
export type ReportSnippetLine = Schemas["ReportSnippetLineOut"];
export type ReportFinding = Schemas["ReportFindingOut"];
export type CoverageRecord = Schemas["ReportCoverageRecordOut"];
export type ReportCoverage = Schemas["ReportCoverageOut"];
/** The names the review was scanned under, recorded at publish so a later rename cannot rewrite a report. */
export type ReportProject = Schemas["ReportProjectOut"];
export type ReportAsset = Schemas["ReportAssetOut"];
/** The run manifest the report was produced with: schema, classifier, versions, budgets and the limits digest. */
export type ReportManifest = Schemas["ReportManifestOut"];
/** One thing the owner declared: a contract, an imported observation or an internal policy (E1.4). */
export type ReportDeclaredItem = Schemas["ReportDeclaredItemOut"];
/** The `declared` section: what the owner says, kept apart from what the review observed. */
export type ReportDeclared = Schemas["ReportDeclaredOut"];
/** The `observed` section: where the findings were observed, and where their entries are. */
export type ReportObserved = Schemas["ReportObservedOut"];
/**
 * A static answer that stood in for model judgment (D4): the unit whose model was unreachable, the public reason code,
 * the fixed message a reader is shown, and what the failed request cost. `degraded` is true on every one the engine
 * records, and the review is not a full model review when the list is not empty.
 */
export type ReportFallback = Schemas["ReportFallbackOut"];
/** A finding of an earlier review that this review did not observe. */
export type ReportNotObservedFinding = Schemas["ReportNotObservedFindingOut"];
/** A finding of an earlier review that could not be compared with this one, and the reason it could not. */
export type ReportNotComparableFinding = Schemas["ReportNotComparableFindingOut"];
/**
 * This review against the one before it. `not_observed` and `not_comparable` are the findings that were in the earlier
 * review and are not accounted for here, which is what a reader needs to see rather than a single number.
 */
export type ReportComparison = Schemas["ReportComparisonOut"];
/**
 * The body `GET /v1/projects/{project_id}/scans/{scan_id}/report` serves: the stored report, unchanged.
 *
 * Generated from the contract the route declares (`contracts/openapi/tracex.openapi.json`), not written by hand: the
 * backend test `test_report_contract.py` holds that schema to the keys `projection.build_payload` writes, and
 * `report-shape.test.ts` holds this type to a body the projection itself produced.
 */
export type TracexReport = Schemas["TracexReport"];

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
