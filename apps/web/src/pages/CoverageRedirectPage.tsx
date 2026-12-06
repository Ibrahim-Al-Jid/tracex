// The old Inventory address. It named a snapshot rather than a review, which is exactly what the Coverage and files
// screen refuses to do, so it forwards to that screen and keeps whatever the link carried (a review, an anchor).
import { Navigate, useLocation, useParams } from "react-router";

export function CoverageRedirectPage() {
  const { projectId = "" } = useParams();
  const { search, hash } = useLocation();
  return <Navigate to={`/projects/${projectId}/coverage${search}${hash}`} replace />;
}
