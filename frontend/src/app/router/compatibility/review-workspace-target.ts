/**
 * Where a saved report link lands now. The report address is kept alive so an old link still works, and it hands on
 * everything the link carried: the query (which review, which filter) and the fragment (a section someone pointed at).
 * Dropping either would silently change what the reader sees.
 */
export function reviewWorkspaceTarget(projectId: string, scanId: string, search: string, hash: string): string {
  return `/projects/${projectId}/reviews/${scanId}${search}${hash}`;
}
