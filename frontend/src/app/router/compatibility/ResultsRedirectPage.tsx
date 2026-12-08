// The Results section of a project: the newest review's results, since a project has many reviews and a tab needs one
// destination. A link that names a review goes to that review instead of the newest.
import { Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { useSelectedReview } from "../../../modules/assessments/history/ReviewSelector";

import { reviewWorkspaceTarget } from "./review-workspace-target";

export function ResultsRedirectPage() {
  const { projectId = "" } = useParams();
  const { search, hash } = useLocation();
  const [params] = useSearchParams();
  const named = params.get("review") ?? "";
  const { scanId, scans } = useSelectedReview(projectId);

  if (named !== "") return <Navigate to={reviewWorkspaceTarget(projectId, named, search, hash)} replace />;
  // Wait for the list before deciding a project has no review: while it loads, every project looks empty.
  if (scans.isPending) return <p role="status" className="mt-6 text-sm text-fg-muted">Finding the newest review…</p>;
  if (scanId === "") return <Navigate to={`/projects/${projectId}/reviews`} replace />;
  return <Navigate to={reviewWorkspaceTarget(projectId, scanId, search, hash)} replace />;
}
