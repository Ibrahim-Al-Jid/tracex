/** API client: same-origin, CSRF header on mutations, structured errors. No tokens are kept in browser storage. */
import type { components } from "../../generated/schema";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly requestId: string | null,
    public readonly retryable: boolean,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

/** A fresh key per mutation: the API replays the first result if the same key arrives twice (ADR-026). */
function newIdempotencyKey(): string {
  const c = globalThis.crypto;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export class ApiClient {
  private csrf: string | null = null;

  constructor(private readonly fetchImpl: typeof fetch = (...a) => fetch(...a)) {}

  /** Forget the cached CSRF token (logout, identity switch). */
  reset(): void {
    this.csrf = null;
  }

  private async ensureCsrf(): Promise<string> {
    if (this.csrf === null) {
      const session = await this.request<Session>("GET", "/v1/session");
      this.csrf = session.csrf_token;
    }
    return this.csrf;
  }

  /**
   * Binary upload with progress. fetch() cannot report upload progress, so this one path uses XHR.
   * Same CSRF header and Idempotency-Key discipline as every other mutation.
   */
  async upload(path: string, body: Blob, contentType: string, onProgress?: (percent: number) => void): Promise<void> {
    const csrf = await this.ensureCsrf();
    const key = newIdempotencyKey();
    return await new Promise<void>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", path);
      xhr.withCredentials = true;
      xhr.setRequestHeader("Content-Type", contentType);
      xhr.setRequestHeader("X-CSRF-Token", csrf);
      xhr.setRequestHeader("Idempotency-Key", key);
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

  /** `anonymous` requests (sign in, register, reset) have no session and so no CSRF token; the browser sends Origin. */
  async request<T>(method: string, path: string, body?: unknown, extraHeaders: Record<string, string> = {}, anonymous = false): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json", ...extraHeaders };
    if (!SAFE.has(method) && !anonymous) {
      headers["X-CSRF-Token"] = await this.ensureCsrf();
      headers["Idempotency-Key"] = newIdempotencyKey();
    }
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await this.fetchImpl(path, {
      method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (res.status === 204) return undefined as T;
    const payload: unknown = await res.json().catch(() => null);
    if (!res.ok) {
      if (res.status === 401) this.csrf = null;
      const p = (payload ?? {}) as Record<string, unknown>;
      throw new ApiError(
        res.status,
        typeof p.code === "string" ? p.code : "unknown_error",
        typeof p.message === "string" ? p.message : "Something went wrong.",
        typeof p.request_id === "string" ? p.request_id : res.headers.get("X-Request-Id"),
        p.retryable === true,
      );
    }
    return payload as T;
  }
}

// Request bodies come from the generated OpenAPI types. Response bodies are not yet declared in the OpenAPI
// document (docs/gaps.md), so their shapes are written here until they are.
export type ProjectBody = components["schemas"]["ProjectIn"];
export type LoginBody = components["schemas"]["LoginIn"];
export type Account = components["schemas"]["AccountOut"];
export type AccountModel = components["schemas"]["AccountModel"];
export type ResetRequestBody = components["schemas"]["ResetRequestIn"];
export type ResetConfirmBody = components["schemas"]["ResetConfirmIn"];
export type RegisterBody = components["schemas"]["RegisterIn"];
export type ConnectionBody = components["schemas"]["ConnectionIn"];
export type ConnectionVerification = components["schemas"]["ConnectionVerification"];
export type RotateConnectionBody = components["schemas"]["RotateIn"];
/** A scan names the connection it may use, or none for the deterministic-only scan (ADR-037). */
export type ScanBody = components["schemas"]["ScanIn"];
export type AssetDeclarationBody = components["schemas"]["AssetDeclarationIn"];
/** The account-wide answer a scan reads before it may send source to a model. */
export type CodeSharingBody = components["schemas"]["CodeSharingIn"];
/** One repository read into a project: the asset, the installation, `owner/name` and an optional ref. */
export type GitHubIntakeBody = components["schemas"]["IntakeIn"];
export interface Session { account_id: string; csrf_token: string }
export interface Project { id: string; name: string; state: string; created_at: string }
export interface Asset { id: string; identifier: string; kind: string; exposure: string; criticality: string }
export interface Artifact { artifact_id: string; artifact_version_id: string; asset_id: string; kind: string; digest: string; size_bytes: number; created_at: string }
export interface ArtifactList { items: Artifact[]; next_cursor: string | null }
export interface UploadIntent { id: string; upload_url: string }
export interface FinalizedArtifact { artifact_id: string; artifact_version_id: string; reused: boolean }
/** The public run state (ADR-029). Internal values never reach the screen. */
export type ScanState = "queued" | "running" | "completed" | "partial" | "failed" | "cancelled";
export type StageState = "queued" | "running" | "completed" | "skipped" | "failed" | "cancelled";
export interface Scan { scan_id: string; state: ScanState; message: string; ended_at: string | null }
export interface ScanList { items: Scan[]; next_cursor: string | null }
export interface Stage { stage: string; label: string; state: StageState; message: string | null; reason_code: string | null; started_at: string | null; ended_at: string | null }
/** One specialist or reviewer run, in public words (the status contract's `agents`). */
export interface ScanAgent {
  agent_id: string;
  name: string;
  state: StageState;
  reason_code: string | null;
  message: string | null;
  started_at: string | null;
  ended_at: string | null;
  model_calls: number;
  tokens: number;
}

export interface ScanStatus {
  scan_id: string;
  state: ScanState;
  message: string;
  partial: boolean;
  started_at: string | null;
  ended_at: string | null;
  failure: { reason_code?: string; message?: string } | null;
  stages: Stage[];
  /** Specialist and reviewer runs; empty when no model analysis ran. */
  agents: ScanAgent[];
  report_available: boolean;
}
export interface ProjectList { items: Project[]; next_cursor: string | null }
export type ConnectionStatus = ConnectionVerification["status"];
/** The account setting a scan reads to decide whether source code may reach a model. Off by default. */
export interface CodeSharing { share_code_with_models: boolean }
export const getAccount = (c: ApiClient) => c.request<Account>("GET", "/v1/account");
export const editProfile = (c: ApiClient, body: components["schemas"]["ProfileIn"]) => c.request<Account>("PATCH", "/v1/account", body);
export const setAccountModel = (c: ApiClient, preference: AccountModel | null) =>
  c.request<Account>("PUT", "/v1/account/default-model", { preference });
export interface ModelConnection {
  id: string;
  provider: string;
  status: ConnectionStatus;
  created_at: string;
  error_code?: ConnectionVerification["error_code"];
  message?: string;
}

export const getSession = (c: ApiClient) => c.request<Session>("GET", "/v1/session");
export const getCodeSharing = (c: ApiClient) => c.request<CodeSharing>("GET", "/v1/account/code-sharing");
export const setCodeSharing = (c: ApiClient, share: boolean) =>
  c.request<CodeSharing>("PUT", "/v1/account/code-sharing", { share_code_with_models: share } satisfies CodeSharingBody);
export const signIn = (c: ApiClient, body: LoginBody) => {
  c.reset();
  return c.request<void>("POST", "/auth/login", body, {}, true);
};
export const register = (c: ApiClient, body: RegisterBody) => c.request<{ account_id: string }>("POST", "/auth/register", body, {}, true);
export const requestPasswordReset = (c: ApiClient, email: string) =>
  c.request<{ status: string }>("POST", "/auth/password-reset/request", { email } satisfies ResetRequestBody, {}, true);
/**
 * Sets the password the token names and signs out every session of that account (ADR-021). An unknown, used or expired
 * token answers 400 `invalid_reset_token`; a password the policy refuses answers 422 `weak_password` and spends nothing.
 */
export const confirmPasswordReset = (c: ApiClient, token: string, newPassword: string) =>
  c.request<void>("POST", "/auth/password-reset/confirm",
    { token, new_password: newPassword } satisfies ResetConfirmBody, {}, true);
export const logout = (c: ApiClient) => c.request<void>("POST", "/v1/logout");
export const listProjects = (c: ApiClient, cursor?: string | null) =>
  c.request<ProjectList>("GET", cursor ? `/v1/projects?cursor=${encodeURIComponent(cursor)}` : "/v1/projects");
export const getProject = (c: ApiClient, id: string) => c.request<Project>("GET", `/v1/projects/${encodeURIComponent(id)}`);
export const createProject = (c: ApiClient, name: string) => c.request<Project>("POST", "/v1/projects", { name } satisfies ProjectBody);
/** Renaming keeps the project's id, its artifacts and its reviews; only the name changes (ADR-019). */
export const renameProject = (c: ApiClient, id: string, name: string) =>
  c.request<Project>("PATCH", `/v1/projects/${encodeURIComponent(id)}`, { name } satisfies ProjectBody);
/**
 * Deleting starts the restore window. The project leaves `active`, so every project-scoped read answers 404 from the
 * moment the delete commits; a restore inside the window brings the project and its data back (ADR-019, ADR-027).
 */
export const deleteProject = (c: ApiClient, id: string) =>
  c.request<components["schemas"]["ProjectDeletingOut"]>("DELETE", `/v1/projects/${encodeURIComponent(id)}`);
/** Restores a project whose window is still open. A closed window answers 410 `restore_window_closed`. */
export const restoreProject = (c: ApiClient, id: string) =>
  c.request<Project>("POST", `/v1/projects/${encodeURIComponent(id)}/restore`);
export const listConnections = (c: ApiClient) => c.request<{ items: ModelConnection[] }>("GET", "/v1/model-connections");

/**
 * The provider ids this deployment accepts, read from the catalogue the gateway dispatches to. The form offers these and
 * nothing else: a free-text provider lets someone name one nothing serves, and the connection is created and then fails.
 */
export const listModelProviders = (c: ApiClient) => c.request<{ items: string[] }>("GET", "/v1/model-connections/providers");
export const listConnectionModels = (c: ApiClient, id: string) =>
  c.request<components["schemas"]["ModelListOut"]>("GET", `/v1/model-connections/${encodeURIComponent(id)}/models`);
export const createConnection = (c: ApiClient, body: ConnectionBody) => c.request<ModelConnection>("POST", "/v1/model-connections", body);
export const verifyConnection = (c: ApiClient, id: string) =>
  c.request<ConnectionVerification>("POST", `/v1/model-connections/${encodeURIComponent(id)}/verify`);
export const rotateConnection = (c: ApiClient, id: string, body: RotateConnectionBody) =>
  c.request<ModelConnection>("POST", `/v1/model-connections/${encodeURIComponent(id)}/rotate`, body);
export const listAssets = (c: ApiClient, projectId: string, cursor?: string | null) =>
  c.request<{ items: Asset[]; next_cursor: string | null }>(
    "GET", `/v1/projects/${encodeURIComponent(projectId)}/assets${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
  );
export const createAsset = (c: ApiClient, projectId: string, identifier: string) =>
  c.request<Asset>("POST", `/v1/projects/${encodeURIComponent(projectId)}/assets`, { identifier });
/** The owner's own declaration of how an asset is reached and how important it is (ADR-036); omitted fields keep theirs. */
export const declareAsset = (c: ApiClient, projectId: string, assetId: string, body: AssetDeclarationBody) =>
  c.request<Asset>("PATCH",
    `/v1/projects/${encodeURIComponent(projectId)}/assets/${encodeURIComponent(assetId)}`, body);
export const listArtifacts = (c: ApiClient, projectId: string, page: PageQuery = {}) =>
  c.request<ArtifactList>("GET", `/v1/projects/${encodeURIComponent(projectId)}/artifacts${pageQuery(page)}`);
/** The files one artifact version was found to hold. `snapshot` null means no review has read the version yet. */
export const getInventory = (c: ApiClient, projectId: string, artifactVersionId: string, page: PageQuery = {}) =>
  c.request<components["schemas"]["InventoryOut"]>("GET",
    `/v1/projects/${encodeURIComponent(projectId)}/artifacts/${encodeURIComponent(artifactVersionId)}/inventory${pageQuery(page)}`);
export const createUploadIntent = (c: ApiClient, projectId: string, body: { asset_id: string; expected_size: number; expected_digest: string }) =>
  c.request<UploadIntent>("POST", `/v1/projects/${encodeURIComponent(projectId)}/upload-intents`, body);
export const finalizeUpload = (c: ApiClient, projectId: string, intentId: string) =>
  c.request<FinalizedArtifact>("POST", `/v1/projects/${encodeURIComponent(projectId)}/artifacts/finalize`, { intent_id: intentId });
export const listScans = (c: ApiClient, projectId: string, page: PageQuery = {}) =>
  c.request<ScanList>("GET", `/v1/projects/${encodeURIComponent(projectId)}/scans${pageQuery(page)}`);
export const createScan = (c: ApiClient, projectId: string, body: ScanBody) =>
  c.request<{ scan_id: string }>("POST", `/v1/projects/${encodeURIComponent(projectId)}/scans`, body);
export const getScanStatus = (c: ApiClient, projectId: string, scanId: string) =>
  c.request<ScanStatus>("GET", `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/status`);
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
/** The findings and evidence routes' bodies are declared in the OpenAPI, so these come from the generated types. */
/** The override's request and answer are in the OpenAPI document, so both come from the generated types. */
export type OverrideBody = components["schemas"]["OverrideIn"];
export type OverrideResult = components["schemas"]["OverrideOut"];
export type FindingList = components["schemas"]["FindingListOut"];
export type Finding = components["schemas"]["FindingOut"];
export type EvidenceList = components["schemas"]["EvidenceListOut"];
export type Evidence = components["schemas"]["EvidenceOut"];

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
export const getReport = (c: ApiClient, projectId: string, scanId: string) =>
  c.request<TracexReport>("GET", `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/report`);
/** Cursor pagination, as the API declares it (ADR-022): an absent limit takes the server's page size. */
export interface PageQuery { limit?: number; cursor?: string | null }

function pageQuery(page: PageQuery): string {
  const p = new URLSearchParams();
  if (page.limit !== undefined) p.set("limit", String(page.limit));
  if (typeof page.cursor === "string" && page.cursor !== "") p.set("cursor", page.cursor);
  const s = p.toString();
  return s === "" ? "" : `?${s}`;
}

/** One review's findings, cursor-paginated; `scan_state` says whether that review has finished. */
export const listFindings = (c: ApiClient, projectId: string, scanId: string, page: PageQuery = {}) =>
  c.request<FindingList>("GET",
    `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/findings${pageQuery(page)}`);

export const getFinding = (c: ApiClient, projectId: string, scanId: string, findingId: string) =>
  c.request<Finding>("GET",
    `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/findings/${encodeURIComponent(findingId)}`);

/**
 * A person's priority for one finding, replacing the one the review recorded. It is project-scoped, not review-scoped:
 * the override outlives the review that raised the finding, and the reason travels with it.
 */
export const overrideFinding = (c: ApiClient, projectId: string, findingId: string, body: OverrideBody) =>
  c.request<OverrideResult>("PUT",
    `/v1/projects/${encodeURIComponent(projectId)}/findings/${encodeURIComponent(findingId)}/override`, body);

/** Every evidence row the review stored: locators and digests. The snippet is in the report body, not here. */
export const listEvidence = (c: ApiClient, projectId: string, scanId: string, page: PageQuery = {}) =>
  c.request<EvidenceList>("GET",
    `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/evidence${pageQuery(page)}`);

export const getEvidence = (c: ApiClient, projectId: string, scanId: string, evidenceId: string) =>
  c.request<Evidence>("GET",
    `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/evidence/${encodeURIComponent(evidenceId)}`);

export const cancelScan = (c: ApiClient, projectId: string, scanId: string) =>
  c.request<{ state: string }>("POST", `/v1/projects/${encodeURIComponent(projectId)}/scans/${encodeURIComponent(scanId)}/cancel`);
export const revokeConnection = (c: ApiClient, id: string) => c.request<void>("DELETE", `/v1/model-connections/${encodeURIComponent(id)}`);

/** A read-only GitHub App installation the account registered. Nothing here writes to GitHub. */
export interface GitHubInstallation {
  id: string;
  installation_id: string;
  permissions: Record<string, string>;
  state: string;
  created_at: string;
}
export interface GitHubInstallationList { items: GitHubInstallation[]; next_cursor: string | null }
export interface GitHubRepository { repository_id: number; full_name: string; private: boolean; default_branch: string }
export interface GitHubIntake {
  artifact_id: string;
  artifact_version_id: string;
  reused: boolean;
  repository: string;
  commit: string;
  ref: string;
}
/**
 * What the App can see on GitHub. A person recognises an account login, not a numeric installation id, so the screen
 * offers these and keeps the id for troubleshooting only.
 */
export interface AvailableInstallation {
  installation_id: string;
  account_login: string | null;
  account_type: string | null;
  permissions: Record<string, string>;
  suspended: boolean;
  registered: boolean;
  claimed: boolean;
  read_only: boolean;
}
export const listAvailableGitHubInstallations = (c: ApiClient) =>
  c.request<{ items: AvailableInstallation[] }>("GET", "/v1/github/available-installations");
export const listGitHubInstallations = (c: ApiClient) =>
  c.request<GitHubInstallationList>("GET", "/v1/github/installations");
export const listGitHubRepositories = (c: ApiClient, connectionId: string) =>
  c.request<{ items: GitHubRepository[] }>("GET", `/v1/github/installations/${encodeURIComponent(connectionId)}/repositories`);
/** The branches and tags a repository offers, so the screen offers them rather than asking for free text. */
export interface GitHubRefs { repository: string; branches: string[]; tags: string[] }
/** What a ref names right now. Reading it writes nothing; it is the commit a review would pin. */
export interface ResolvedGitHubRef { repository: string; ref: string; commit: string; committed_at: string | null }
const repositoryPath = (connectionId: string, repository: string) => {
  const [owner, name] = repository.split("/");
  return `/v1/github/installations/${encodeURIComponent(connectionId)}/repositories/${encodeURIComponent(owner ?? "")}/${encodeURIComponent(name ?? "")}`;
};
export const listGitHubRefs = (c: ApiClient, connectionId: string, repository: string) =>
  c.request<GitHubRefs>("GET", `${repositoryPath(connectionId, repository)}/refs`);
export const resolveGitHubRef = (c: ApiClient, connectionId: string, repository: string, ref: string | null) =>
  c.request<ResolvedGitHubRef>(
    "GET",
    `${repositoryPath(connectionId, repository)}/resolve${ref === null || ref === "" ? "" : `?ref=${encodeURIComponent(ref)}`}`,
  );
export const importGitHubRepository = (c: ApiClient, projectId: string, body: GitHubIntakeBody) =>
  c.request<GitHubIntake>("POST", `/v1/projects/${encodeURIComponent(projectId)}/github-intakes`, body);
