// REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
import { useParams } from "react-router";
import { ApiError } from "../api/client";
import { useProject } from "../features/projects/hooks";
import { describeError } from "../lib/errors";

export function ProjectOverviewPage() {
  const { projectId = "" } = useParams();
  const q = useProject(projectId);
  if (q.isPending) return <p role="status">Loading…</p>;
  if (q.error instanceof ApiError && q.error.status === 404) return <p role="alert">This project does not exist or you do not have access.</p>;
  if (q.isError) return <p role="alert">{describeError(q.error)}</p>;
  return (
    <section aria-labelledby="overview-h">
      <h1 id="overview-h" className="text-xl font-semibold">{q.data.name}</h1>
      <dl className="mt-2 text-sm">
        <dt className="font-medium">State</dt><dd>{q.data.state}</dd>
        <dt className="mt-1 font-medium">Created</dt><dd>{q.data.created_at}</dd>
      </dl>
    </section>
  );
}
