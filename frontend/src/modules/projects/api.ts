import type { components } from "../../generated/schema";
import type { ApiClient } from "../../shared/api/client";

export type ProjectBody = components["schemas"]["ProjectIn"];
export type Project = components["schemas"]["ProjectOut"];
export type ProjectList = components["schemas"]["ProjectListOut"];

export const listProjects = (c: ApiClient, cursor?: string | null, signal?: AbortSignal) =>
  c.get<ProjectList>(cursor ? `/v1/projects?cursor=${encodeURIComponent(cursor)}` : "/v1/projects", signal);
export const getProject = (c: ApiClient, id: string, signal?: AbortSignal) => c.get<Project>(`/v1/projects/${encodeURIComponent(id)}`, signal);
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
