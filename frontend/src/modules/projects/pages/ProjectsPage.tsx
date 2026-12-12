import { Label, ListBox, Select } from "@heroui/react";
import { Folder, Plus, Search } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useProjects } from "../hooks";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function ProjectsPage() {
  const projects = useProjects();
  const [params, setParams] = useSearchParams();
  const filter = params.get("q") ?? "";
  const sort = params.get("sort") === "name" ? "name" : "recent";
  const all = (projects.data?.items ?? []).filter((project) => project.state === "active");
  const visible = all.filter((project) => project.name.toLowerCase().includes(filter.trim().toLowerCase()))
    .sort((a, b) => sort === "name" ? a.name.localeCompare(b.name) : b.created_at.localeCompare(a.created_at));

  function setOption(name: string, value: string) {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  }

  return (
    <section aria-labelledby="projects-h">
      <PageHeader title="Projects" titleId="projects-h" actions={
        <Button asChild><Link to="?new=source"><Plus size={16} aria-hidden="true" /> New project</Link></Button>
      } />
      <div className="mt-5 flex flex-wrap items-end gap-3">
        <div className="relative min-w-0 flex-1 basis-52">
          <Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-2.5 z-10 text-fg-subtle" />
          <Input type="search" aria-label="Search projects" value={filter} placeholder="Search projects" className="pl-9"
            onChange={(event) => setOption("q", event.target.value)} />
        </div>
        <Select value={sort} onChange={(value) => setOption("sort", value === "name" ? "name" : "")} className="w-full sm:w-48">
          <Label className="sr-only">Sort projects</Label>
          <Select.Trigger><Select.Value /><Select.Indicator /></Select.Trigger>
          <Select.Popover>
            <ListBox>
              <ListBox.Item id="recent" textValue="Newest first">Newest first</ListBox.Item>
              <ListBox.Item id="name" textValue="Name A–Z">Name A–Z</ListBox.Item>
            </ListBox>
          </Select.Popover>
        </Select>
      </div>
      {projects.isPending && <LoadingBlock label="Loading projects…" className="mt-5" />}
      {projects.isError && <ErrorNotice className="mt-5" message={describeDisplayError(projects.error)} />}
      {projects.isSuccess && visible.length === 0 && (
        <div className="tx-panel mt-5"><EmptyState icon={<Folder size={20} />} title={all.length ? "No matching projects" : "No projects yet"}
          line={all.length ? "Try a different project name." : "Create a project to review a ZIP archive or GitHub repository."} /></div>
      )}
      {visible.length > 0 && (
        <ul className="tx-panel mt-5 divide-y divide-border" aria-label="Active projects">
          {visible.map((project) => (
            <li key={project.id}>
              <Link to={`/projects/${project.id}/overview`} className="flex min-h-14 items-center gap-3 rounded-md p-3 hover:bg-surface-hover">
                <span className="tx-icon-tile size-9"><Folder size={16} aria-hidden="true" /></span>
                <span className="min-w-0 flex-1 break-words text-sm font-semibold">{project.name}</span>
                <time dateTime={project.created_at} className="shrink-0 text-xs text-fg-subtle">{formatDate(project.created_at)}</time>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
