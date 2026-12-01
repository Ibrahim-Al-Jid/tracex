// REFERENCE SPIKE, not finished R1 work: deliberately minimal; R1 replaces or extends it. See docs/foundation/r1-boundary.md
import { Link } from "react-router";
import { ProjectForm } from "../features/projects/ProjectForm";
import { useProjects } from "../features/projects/hooks";
import { describeError } from "../lib/errors";

export function ProjectsPage() {
  const q = useProjects();
  return (
    <section aria-labelledby="projects-h">
      <h1 id="projects-h" className="text-xl font-semibold">Projects</h1>
      {q.isPending && <p role="status">Loading…</p>}
      {q.isError && <p role="alert">{describeError(q.error)}</p>}
      {q.data && q.data.items.length === 0 && <p className="mt-2">No projects yet. Create the first one below.</p>}
      {q.data && q.data.items.length > 0 && (
        <ul className="mt-2 list-disc pl-5">
          {q.data.items.map((p) => <li key={p.id}><Link className="underline" to={`/projects/${p.id}/overview`}>{p.name}</Link></li>)}
        </ul>
      )}
      <ProjectForm />
    </section>
  );
}
