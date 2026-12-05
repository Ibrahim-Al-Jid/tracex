import { FolderKanban, FolderPlus, Settings2 } from "lucide-react";
import { Link, NavLink, useMatch } from "react-router";
import { BrandMark } from "../components/BrandMark";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { useProjects } from "../features/projects/hooks";
import { cn } from "../lib/utils";

function NavRow({ to, icon: Icon, children, onNavigate }: { to: string; icon: typeof FolderKanban; children: string; onNavigate?: () => void }) {
  return (
    <NavLink
      to={to}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(
          "flex h-8 items-center gap-2 rounded-md px-2 text-sm",
          isActive ? "bg-surface-raised text-fg" : "text-fg-muted hover:bg-surface-hover hover:text-fg",
        )
      }
    >
      <Icon size={15} aria-hidden="true" className="shrink-0" />
      {children}
    </NavLink>
  );
}

/** The navigation rail. Shared by the desktop rail and the mobile drawer so the two never drift. */
export function SidebarContent({
  onNavigate,
  onOpenSwitcher,
  onSignOut,
}: {
  onNavigate?: () => void;
  onOpenSwitcher: () => void;
  onSignOut: () => void;
}) {
  const projects = useProjects();
  const match = useMatch("/projects/:projectId/*");
  const activeId = match?.params.projectId ?? null;
  const recent = (projects.data?.items ?? []).slice(0, 6);

  return (
    <div className="flex h-full flex-col p-3">
      <div className="flex items-center gap-2 px-2 py-1.5">
        <BrandMark />
        <span className="text-sm font-semibold tracking-tight">TraceX</span>
        <Badge tone="neutral" className="ml-auto">Phase 1</Badge>
      </div>

      <button
        type="button"
        onClick={onOpenSwitcher}
        className="mt-3 flex h-8 w-full items-center gap-2 rounded-md border border-border bg-surface px-2 text-left text-xs text-fg-subtle hover:border-border-strong hover:text-fg-muted"
      >
        <span className="flex-1">Search projects</span>
        <kbd className="rounded border border-border bg-surface-raised px-1 py-0.5 font-mono text-[10px] text-fg-subtle">⌘K</kbd>
      </button>

      <nav aria-label="Primary" className="mt-4 space-y-0.5">
        <NavRow to="/projects" icon={FolderKanban} onNavigate={onNavigate}>Projects</NavRow>
        {/* An action, not a place, so it is a link that never claims to be the current section. */}
        <Link
          to="/projects?new=1"
          onClick={onNavigate}
          className="flex h-8 items-center gap-2 rounded-md px-2 text-sm text-fg-muted hover:bg-surface-hover hover:text-fg"
        >
          <FolderPlus size={15} aria-hidden="true" className="shrink-0" />
          New Project
        </Link>
        <NavRow to="/settings" icon={Settings2} onNavigate={onNavigate}>Settings</NavRow>
      </nav>

      <div className="mt-6 min-h-0 flex-1">
        <p className="px-2 text-[0.6875rem] font-medium tracking-wider text-fg-subtle uppercase">Recent projects</p>
        <ul className="mt-1 space-y-0.5">
          {recent.map((p) => (
            <li key={p.id}>
              <NavLink
                to={`/projects/${p.id}/overview`}
                onClick={onNavigate}
                className={cn(
                  "flex h-7 items-center gap-2 truncate rounded-md px-2 text-[0.8125rem]",
                  p.id === activeId ? "bg-surface-raised text-fg" : "text-fg-muted hover:bg-surface-hover hover:text-fg",
                )}
              >
                <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", p.state === "active" ? "bg-ok" : "bg-fg-subtle")} />
                <span className="truncate">{p.name}</span>
              </NavLink>
            </li>
          ))}
          {projects.isSuccess && recent.length === 0 && <li className="px-2 py-1 text-[0.8125rem] text-fg-subtle">No projects yet</li>}
        </ul>
      </div>

      <div className="mt-3 border-t border-border pt-3">
        <Button variant="ghost" size="sm" className="w-full justify-start" onClick={onSignOut}>Sign out</Button>
      </div>
    </div>
  );
}
