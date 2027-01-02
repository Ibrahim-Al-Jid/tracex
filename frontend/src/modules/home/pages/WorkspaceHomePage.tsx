import { ArrowRight, FileArchive, FileCode, Folder, GitBranch, Layers, PlayCircle } from "lucide-react";
import { Link } from "react-router";
import { useAccount } from "../../account";
import { mib, useArchiveLimit } from "../../intake";
import { useProjects } from "../../projects";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { Button } from "../../../shared/ui/forms/button";
import { formatDate } from "../../../shared/utilities/date";
import "./workspace-home.css";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const inputs = [
  { kind: "source", title: "Scan source code", description: "Upload a ZIP archive of your codebase.", detail: "ZIP archive", icon: FileArchive },
  { kind: "github", title: "GitHub repository", description: "Import a repository from your connected account.", detail: "Read-only · branch or tag", icon: GitBranch },
] as const;

export function WorkspaceHomePage() {
  const { data: account } = useAccount();
  const projects = useProjects();
  // The size comes from the account, so the tile states the limit this server enforces rather than the deployed one.
  const archiveLimit = useArchiveLimit();
  const email = account?.email?.trim().toLowerCase();
  const displayName = account?.name?.trim();
  const displayNameKey = displayName?.toLowerCase();
  const name = account?.username?.trim() || (
    displayName && !displayName.includes("@") && displayNameKey !== email?.split("@")[0] ? displayName : null
  );
  const recent = (projects.data?.items ?? []).filter((project) => project.state === "active")
    .sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 3);
  // "Pick up where you left off": the project the reader was in last, which is what this screen already knows. Its
  // reviews are one step away rather than a second request here: a home screen that asks every project for its scans
  // to say one line is a request per project on every visit.
  const latestProject = recent[0];

  return (
    <section className="tx-home space-y-7 sm:space-y-9" aria-labelledby="workspace-home-h">
      <header className="tx-home-welcome relative isolate overflow-hidden rounded-2xl px-5 py-7 sm:px-8 sm:py-10">
        <h1 id="workspace-home-h" className="max-w-[24ch] break-words text-3xl font-semibold tracking-tight sm:text-4xl">
          {name ? <>Welcome, <span className="text-accent">{name}</span></> : <>Welcome to <span className="text-accent">TraceX</span></>}
        </h1>
        <p className="mt-3 max-w-lg text-sm text-fg-muted sm:text-base">Evidence-backed security reviews for your source code.</p>
      </header>

      <section aria-labelledby="scan-target-h" className="tx-target-panel tx-panel space-y-4 p-4 sm:p-6">
        <div className="flex items-start gap-3">
          <span className="tx-target-mark mt-0.5" aria-hidden="true"><FileCode size={16} /></span>
          <div>
            <h2 id="scan-target-h" className="text-xl font-semibold tracking-tight">Scan target</h2>
            <p className="mt-1 text-sm text-fg-muted">Choose the source you want to review.</p>
          </div>
        </div>
        <div className="grid gap-3 lg:grid-cols-2 lg:gap-4">
          {inputs.map(({ kind, title, description, detail, icon: Icon }) => (
            <Link key={kind} to={`/home?new=${kind}`} className="tx-panel tx-interactive tx-home-input grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-3 p-4 sm:gap-4 sm:p-5">
              <span className="tx-icon-tile size-11 sm:size-14"><Icon size={20} aria-hidden="true" /></span>
              <div className="min-w-0 flex-1">
                <h3 className="text-base font-semibold sm:text-lg">{title}</h3>
                <p className="mt-1 text-sm text-fg-muted">{description}</p>
                <p className="mt-3 text-xs font-medium text-fg-subtle">
                  {kind === "source" && archiveLimit !== undefined ? `ZIP · up to ${mib(archiveLimit)}` : detail}
                </p>
              </div>
              <span className="grid size-8 shrink-0 place-items-center rounded-full bg-accent-soft text-accent sm:size-10">
                <ArrowRight size={16} aria-hidden="true" />
              </span>
            </Link>
          ))}
        </div>
      </section>

      <section aria-labelledby="recent-projects-h" className="border-t border-border pt-5 sm:pt-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="recent-projects-h" className="flex items-center gap-2 text-lg font-semibold">
            <Layers size={16} aria-hidden="true" className="text-accent" /> Recent projects
          </h2>
          <Link to="/home/projects" className="inline-flex min-h-8 items-center gap-1 text-sm font-medium text-accent hover:underline">
            Browse projects <ArrowRight size={14} aria-hidden="true" />
          </Link>
        </div>
        {projects.isPending && <p role="status" className="mt-3 text-sm text-fg-muted">Loading recent projects…</p>}
        {projects.isError && <ErrorNotice className="mt-3 text-sm" message="Recent projects could not be loaded." />}
        {projects.isSuccess && recent.length === 0 && (
          <EmptyState
            icon={<Folder size={20} />}
            title="No projects yet"
            line="A project holds one codebase and every review of it. Add a ZIP archive or a GitHub repository to start."
            action={
              <Button asChild size="sm">
                <Link to="/home?new=source">Add a codebase</Link>
              </Button>
            }
          />
        )}
        {recent.length > 0 && (
          <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {recent.map((project) => (
              <li key={project.id} className="min-w-0">
                <Link to={`/projects/${project.id}/overview`}
                  className="tx-panel tx-interactive flex h-full items-center gap-3 p-4">
                  <span className="tx-icon-tile size-9"><Folder size={16} aria-hidden="true" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{project.name}</span>{" "}
                    <time dateTime={project.created_at} className="mt-1 block text-xs text-fg-muted">{formatDate(project.created_at)}</time>
                  </span>
                  <ArrowRight size={14} aria-hidden="true" className="shrink-0 text-accent" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {latestProject !== undefined && (
        <section aria-labelledby="resume-h" className="tx-panel flex flex-wrap items-center gap-3 p-4">
          <span aria-hidden="true" className="tx-icon-tile size-9"><PlayCircle size={16} /></span>
          <div className="min-w-0 flex-1">
            <h2 id="resume-h" className="text-sm font-semibold">Pick up where you left off</h2>
            <p className="mt-1 text-xs text-fg-muted">{latestProject.name}, last used {formatDate(latestProject.created_at)}</p>
          </div>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/projects/${latestProject.id}/reviews`}>Its reviews <ArrowRight size={14} aria-hidden="true" /></Link>
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/projects/${latestProject.id}/overview`}>Open project</Link>
          </Button>
        </section>
      )}
    </section>
  );
}
