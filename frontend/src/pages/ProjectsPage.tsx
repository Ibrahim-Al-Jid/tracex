import { ArrowRight, FileCode, Folder, GitBranch, Layers } from "lucide-react";
import { Link } from "react-router";
import { useAccount } from "../features/account/hooks";
import { useProjects } from "../features/projects/hooks";
import { formatDate } from "../lib/date";
import "./workspace-home.css";

const inputs = [
  { kind: "source", title: "Scan source code", description: "Upload a ZIP archive of your codebase.", icon: FileCode },
  { kind: "github", title: "GitHub repository", description: "Import a repository from your connected account.", icon: GitBranch },
] as const;

export function WorkspaceHomePage() {
  const { data: account } = useAccount();
  const projects = useProjects();
  const email = account?.email?.trim().toLowerCase();
  const displayName = account?.name?.trim();
  const displayNameKey = displayName?.toLowerCase();
  const name = account?.username?.trim() || (
    displayName && !displayName.includes("@") && displayNameKey !== email?.split("@")[0] ? displayName : null
  );
  const recent = (projects.data?.items ?? []).filter((project) => project.state === "active")
    .sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 3);

  return (
    <section className="space-y-8 sm:space-y-10" aria-labelledby="workspace-home-h">
      <header className="tx-home-welcome relative isolate overflow-hidden rounded-2xl px-5 py-12 text-center sm:py-16">
        <h1 id="workspace-home-h" className="text-balance break-words text-3xl font-semibold tracking-tight sm:text-5xl">
          {name ? <>Welcome, <span className="text-accent">{name}</span></> : <>Welcome to <span className="text-accent">TraceX</span></>}
        </h1>
        <p className="mx-auto mt-3 max-w-lg text-sm text-fg-muted sm:text-base">Evidence-backed security reviews for your source code.</p>
      </header>

      <section aria-labelledby="scan-target-h" className="space-y-4">
        <div className="border-s-2 border-accent ps-3">
          <h2 id="scan-target-h" className="text-xl font-semibold tracking-tight">Scan target</h2>
          <p className="mt-1 text-sm text-fg-muted">Choose the source you want to review.</p>
        </div>
        <div className="grid gap-3 lg:grid-cols-2 lg:gap-4">
          {inputs.map(({ kind, title, description, icon: Icon }) => (
            <Link key={kind} to={`/home?new=${kind}`} className="tx-panel tx-interactive tx-home-input flex items-center gap-3 p-4 sm:gap-4 sm:p-5">
              <span className="tx-icon-tile size-11 sm:size-14"><Icon size={20} aria-hidden="true" /></span>
              <div className="min-w-0 flex-1">
                <h3 className="text-base font-semibold sm:text-lg">{title}</h3>
                <p className="mt-1 text-sm text-fg-muted">{description}</p>
              </div>
              <span className="grid size-8 shrink-0 place-items-center rounded-full bg-accent-soft text-accent sm:size-10">
                <ArrowRight size={16} aria-hidden="true" />
              </span>
            </Link>
          ))}
        </div>
      </section>

      <section aria-labelledby="recent-projects-h" className="border-t border-border pt-5 sm:pt-6">
        <h2 id="recent-projects-h" className="flex items-center gap-2 text-lg font-semibold">
          <Layers size={16} className="text-accent" aria-hidden="true" /> Recent projects
        </h2>
        {projects.isPending && <p role="status" className="mt-3 text-sm text-fg-muted">Loading recent projects…</p>}
        {projects.isError && <p role="alert" className="mt-3 text-sm text-danger">Recent projects could not be loaded.</p>}
        {projects.isSuccess && recent.length === 0 && <p className="mt-3 text-sm text-fg-muted">No projects yet.</p>}
        {recent.length > 0 && (
          <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {recent.map((project) => (
              <li key={project.id} className="min-w-0">
                <Link to={`/projects/${project.id}/overview`} aria-label={project.name}
                  className="tx-panel tx-interactive flex h-full items-center gap-3 p-4">
                  <span className="tx-icon-tile size-9"><Folder size={16} aria-hidden="true" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{project.name}</span>
                    <time dateTime={project.created_at} className="mt-1 block text-xs text-fg-muted">{formatDate(project.created_at)}</time>
                  </span>
                  <ArrowRight size={14} aria-hidden="true" className="shrink-0 text-accent" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </section>
  );
}
