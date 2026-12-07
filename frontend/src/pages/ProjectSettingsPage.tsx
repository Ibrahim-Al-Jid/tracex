// Owner 2, M5: the project's own settings - its name, how its assets are reached and how much they matter, and the way
// out. They were spread over the overview: a rename in its header and a delete panel at the foot of the page, next to
// the work. A project is changed here, and the work stays where the work is.
import { ChevronRight, Pencil } from "lucide-react";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Button } from "../components/ui/button";
import { PageHeader } from "../components/ui/page-header";
import { useProject } from "../features/projects/hooks";
import { ProjectLifecycle } from "../features/projects/ProjectLifecycle";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { RenameProjectDialog } from "../features/projects/RenameProjectDialog";
import { AssetDeclarations } from "../features/uploads/AssetDeclarations";
import { describeError } from "../lib/errors";

export function ProjectSettingsPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const [renaming, setRenaming] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  if (project.isPending) return <p role="status">Loading this project…</p>;
  if (project.isError) return <p role="alert">{describeError(project.error)}</p>;
  const p = project.data;

  return (
    <section aria-labelledby="project-settings-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{p.name}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Settings</span>
      </nav>

      <PageHeader
        title={p.name}
        titleId="project-settings-h"
        titleRef={headingRef}
        titleTabIndex={-1}
        meta="Project settings: the name, how its assets are ranked, and the way out."
        actions={
          <Button variant="outline" size="sm" onClick={() => setRenaming(true)}>
            <Pencil size={14} aria-hidden="true" /> Rename
          </Button>
        }
      />

      <ProjectTabs projectId={projectId} />

      <div className="mt-5 space-y-4">
        <AssetDeclarations projectId={projectId} />
        {/* Deleting a project makes every screen for it unreadable, so the reader is taken to the one screen that says
            so and offers the restore the window allows. */}
        <ProjectLifecycle
          projectId={projectId}
          state={p.state}
          name={p.name}
          onDeleted={() => navigate(`/projects/${projectId}/overview`, { replace: true })}
        />
      </div>

      <RenameProjectDialog
        projectId={projectId}
        currentName={p.name}
        open={renaming}
        onOpenChange={setRenaming}
        onRenamed={() => headingRef.current?.focus()}
      />
    </section>
  );
}
