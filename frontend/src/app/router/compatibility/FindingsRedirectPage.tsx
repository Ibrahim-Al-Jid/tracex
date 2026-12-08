// The findings address, kept alive: a link saved before results moved to the review workspace lands on that review's
// results, and everything it carried (its query and its fragment) goes with it. With no review named it goes to the
// newest review, and with no review at all to the review history, because there is nothing to list.
import { Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { useSelectedReview } from "../../../modules/assessments/history/ReviewSelector";

/** Where a findings link lands now, carrying the query and the fragment it came with. */
export function findingsRedirectTarget(projectId: string, scanId: string, search: string, hash: string): string {
  return `/projects/${projectId}/reviews/${scanId}${search}${hash}`;
}

/** The newest review of this project, for a link that named none. */
function NewestReview({ projectId, search, hash }: { projectId: string; search: string; hash: string }) {
  const { scanId, scans } = useSelectedReview(projectId);
  // Wait for the list before deciding: while it is still loading, "no review" would send a reader to the history of a
  // project that has reviews.
  if (scans.isPending) return <p role="status" className="mt-6 text-sm text-fg-muted">Finding the newest review…</p>;
  if (scanId === "") return <Navigate to={`/projects/${projectId}/reviews`} replace />;
  return <Navigate to={findingsRedirectTarget(projectId, scanId, search, hash)} replace />;
}

export function FindingsRedirectPage() {
  const { projectId = "" } = useParams();
  const { search, hash } = useLocation();
  const [params] = useSearchParams();
  const named = params.get("review") ?? "";
  // A named review needs no lookup: the address already says where to go, and asking for the list first would be a
  // request whose answer the reader is not waiting for.
  if (named !== "") return <Navigate to={findingsRedirectTarget(projectId, named, search, hash)} replace />;
  return <NewestReview projectId={projectId} search={search} hash={hash} />;
}
