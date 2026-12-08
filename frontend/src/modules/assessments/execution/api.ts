import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";
import { pageQuery, type PageQuery } from "../../../shared/api/pagination";

/** A scan names the connection it may use, or none for the deterministic-only scan (ADR-037). */
export type ScanBody = components["schemas"]["ScanIn"];
/** The public run state (ADR-029). Internal values never reach the screen. */
export type ScanState = "queued" | "running" | "completed" | "partial" | "failed" | "cancelled";
export type StageState = "queued" | "running" | "completed" | "skipped" | "failed" | "cancelled";
// Generated state fields are open strings. Keep the public state vocabulary and older status payloads at this boundary.
export type Scan = Omit<components["schemas"]["ScanOut"], "state"> & { state: ScanState };
export type ScanList = Omit<components["schemas"]["ScanListOut"], "items"> & { items: Scan[] };
export type Stage = Omit<components["schemas"]["StageOut"], "state"> & { state: StageState };

/** One specialist or reviewer run, in public words (the status contract's `agents`). */
export type ScanAgent = Omit<components["schemas"]["AgentOut"], "state"> & { state: StageState };

/** Current status uses FailureOut.code. Keep reading reason_code on older payloads. */
type ScanFailure = Partial<components["schemas"]["FailureOut"]> & { reason_code?: string };

export type ScanStatus = Pick<components["schemas"]["StatusOut"],
  "scan_id" | "message" | "partial" | "started_at" | "ended_at" | "report_available"> & {
  state: ScanState;
  failure: ScanFailure | null;
  stages: Stage[];
  agents: ScanAgent[];
};

export const listScans = (c: ApiClient, projectId: string, page: PageQuery = {}, signal?: AbortSignal) =>
  c.get<ScanList>(`/v1/projects/${encodeURIComponent(projectId)}/scans${pageQuery(page)}`, signal);
export const createScan = (c: ApiClient, projectId: string, body: ScanBody, idempotencyKey?: string) =>
  c.request<components["schemas"]["ScanCreatedOut"]>(
    "POST",
    `/v1/projects/${encodeURIComponent(projectId)}/scans`,
    body,
    {},
    false,
    undefined,
    idempotencyKey,
  );
export const getScanStatus = (c: ApiClient, projectId: string, scanId: string, signal?: AbortSignal) =>
  c.get<ScanStatus>(`/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/status`, signal);
export const cancelScan = (c: ApiClient, projectId: string, scanId: string) =>
  c.request<components["schemas"]["ScanCancelledOut"]>("POST", `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/cancel`);
