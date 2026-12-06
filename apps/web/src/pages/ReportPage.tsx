// The report address, kept alive: a link saved before results moved to the review workspace still lands on the same
// review, and the address it lands on names the run.
import { Navigate, useParams } from "react-router";

export function ReportPage() {
  const { projectId = "", scanId = "" } = useParams();
  return <Navigate to={`/projects/${projectId}/reviews/${scanId}`} replace />;
}
