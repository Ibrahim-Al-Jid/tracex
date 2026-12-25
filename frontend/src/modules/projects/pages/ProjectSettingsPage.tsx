// Owner 2, M5: the project's own settings - its name, how its assets are reached and how much they matter, and the way
// out. They were spread over the overview: a rename in its header and a delete panel at the foot of the page, next to
// the work. A project is changed here, and the work stays where the work is.
import { ChevronRight, Pencil } from "lucide-react";
import { useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { useProject } from "../hooks";
import { ProjectTabs } from "../ProjectTabs";
import { RenameProjectDialog } from "../RenameProjectDialog";
import { ArtifactLinks, AssetDeclarations, ObservationsPanel, PoliciesPanel } from "../../intake";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function ProjectSettingsPage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const [renaming, setRenaming] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  if (project.isPending) return <p role="status">Loading this project…</p>;
  if (project.isError) return <ErrorNotice message={describeDisplayError(project.error)} />;
  const p = project.data;

  return (
    <section aria-labelledby="project-settings-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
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
        meta="Manage the project name and asset exposure."
        actions={
          <Button variant="outline" size="sm" onClick={() => setRenaming(true)}>
            <Pencil size={14} aria-hidden="true" /> Rename
          </Button>
        }
      />

      <ProjectTabs projectId={projectId} />

      <div className="mt-5 space-y-4">
        <AssetDeclarations projectId={projectId} />
        <ArtifactLinks projectId={projectId} />
        <ObservationsPanel projectId={projectId} />
        <PoliciesPanel projectId={projectId} />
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
