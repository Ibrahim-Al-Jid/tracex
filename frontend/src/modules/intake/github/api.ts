import type { components } from "../../../generated/schema";
import type { ApiClient } from "../../../shared/api/client";

export type GitHubIntakeBody = components["schemas"]["IntakeIn"];
export type GitHubInstallation = components["schemas"]["InstallationOut"];
export type GitHubInstallationList = components["schemas"]["InstallationListOut"];
export type GitHubRepository = components["schemas"]["RepositoryOut"];
export type GitHubIntake = components["schemas"]["IntakeOut"];
export type AvailableInstallation = components["schemas"]["AvailableInstallationOut"];
export type GitHubRefs = components["schemas"]["RefsOut"];
export type ResolvedGitHubRef = components["schemas"]["ResolvedRefOut"];

export const listAvailableGitHubInstallations = (c: ApiClient, signal?: AbortSignal) =>
  c.get<components["schemas"]["AvailableInstallationListOut"]>("/v1/github/available-installations", signal);
export const listGitHubInstallations = (c: ApiClient, signal?: AbortSignal) =>
  c.get<GitHubInstallationList>("/v1/github/installations", signal);
export const listGitHubRepositories = (c: ApiClient, connectionId: string, signal?: AbortSignal) =>
  c.get<components["schemas"]["RepositoryListOut"]>(`/v1/github/installations/${encodeURIComponent(connectionId)}/repositories`, signal);
const repositoryPath = (connectionId: string, repository: string) => {
  const [owner, name] = repository.split("/");
  return `/v1/github/installations/${encodeURIComponent(connectionId)}/repositories/${encodeURIComponent(owner ?? "")}/${encodeURIComponent(name ?? "")}`;
};
export const listGitHubRefs = (c: ApiClient, connectionId: string, repository: string, signal?: AbortSignal) =>
  c.get<GitHubRefs>(`${repositoryPath(connectionId, repository)}/refs`, signal);
export const resolveGitHubRef = (c: ApiClient, connectionId: string, repository: string, ref: string | null, signal?: AbortSignal) =>
  c.get<ResolvedGitHubRef>(
    `${repositoryPath(connectionId, repository)}/resolve${ref === null || ref === "" ? "" : `?ref=${encodeURIComponent(ref)}`}`,
    signal,
  );
export const importGitHubRepository = (c: ApiClient, projectId: string, body: GitHubIntakeBody) =>
  c.request<GitHubIntake>("POST", `/v1/projects/${encodeURIComponent(projectId)}/github-intakes`, body);

/** Begin the existing same-origin installation redirect. GitHub authorization is handled by the API. */
export function gitHubInstallPath(projectId?: string): string {
  return projectId === undefined ? "/v1/github/install/start" : `/v1/github/install/start?project_id=${encodeURIComponent(projectId)}`;
}
