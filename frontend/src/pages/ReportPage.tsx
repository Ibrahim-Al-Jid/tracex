// The report address, kept alive: a link saved before results moved to the review workspace still lands on the same
// review, and everything it carried (its query and its fragment) goes with it.
import { Navigate, useLocation, useParams } from "react-router";
import { reportRedirectTarget } from "./report-redirect";

export function ReportPage() {
  const { projectId = "", scanId = "" } = useParams();
  const { search, hash } = useLocation();
  return <Navigate to={reportRedirectTarget(projectId, scanId, search, hash)} replace />;
}
