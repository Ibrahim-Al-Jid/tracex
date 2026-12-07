// The old Inventory address. It named a snapshot rather than a review, which is exactly what the Coverage and files
// screen refuses to do, so it forwards to that screen and keeps what a link carried: a review, an anchor. A snapshot
// choice from an old saved link is dropped, because that screen has no snapshot to switch to.
import { Navigate, useLocation, useParams } from "react-router";

export function CoverageRedirectPage() {
  const { projectId = "" } = useParams();
  const { search, hash } = useLocation();
  const carried = new URLSearchParams(search);
  carried.delete("artifact");
  const query = carried.toString();
  return <Navigate to={`/projects/${projectId}/coverage${query === "" ? "" : `?${query}`}${hash}`} replace />;
}
