import { FolderKanban, FolderPlus, LogOut, Search, Settings2 } from "lucide-react";
import { Link, NavLink, useMatch } from "react-router";
import { BrandMark } from "../components/BrandMark";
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
          "tx-rail-link flex min-h-10 items-center gap-2.5 rounded-md px-3 text-sm",
          isActive && "tx-rail-link--active",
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
    <div className="tx-rail-content flex h-full flex-col px-3.5 py-4">
      <div className="flex items-center gap-2.5 px-2 pt-1.5 pb-3">
        <BrandMark size={27} />
        <span className="tx-wordmark text-xl font-bold tracking-tight" aria-label="TraceX">Trace<span>X</span></span>
      </div>

      <button
        type="button"
        onClick={onOpenSwitcher}
        className="tx-rail-search mt-3 flex h-10 w-full items-center gap-2 rounded-md border px-2.5 text-left text-xs"
      >
        <Search size={14} aria-hidden="true" />
        <span className="flex-1">Search projects</span>
        <kbd aria-hidden="true" className="rounded border border-border px-1 py-0.5 font-mono text-[10px]">{/Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘K" : "Ctrl K"}</kbd>
      </button>

      <nav aria-label="Primary" className="mt-5 space-y-1">
        <NavRow to="/projects" icon={FolderKanban} onNavigate={onNavigate}>Projects</NavRow>
        {/* An action, not a place, so it is a link that never claims to be the current section. */}
        <Link
          to="/projects?new=1"
          onClick={onNavigate}
          className="tx-rail-link flex min-h-10 items-center gap-2.5 rounded-md px-3 text-sm"
        >
          <FolderPlus size={15} aria-hidden="true" className="shrink-0" />
          New Project
        </Link>
        <NavRow to="/settings" icon={Settings2} onNavigate={onNavigate}>Settings</NavRow>
      </nav>

      <div className="mt-7 min-h-0 flex-1 overflow-y-auto">
        <p className="px-2 text-[0.6875rem] font-medium tracking-wider text-fg-subtle uppercase">Recent projects</p>
        <ul className="mt-1 space-y-0.5">
          {recent.map((p) => (
            <li key={p.id}>
              <NavLink
                to={`/projects/${p.id}/overview`}
                onClick={onNavigate}
                className={cn(
                  "tx-rail-link flex min-h-9 items-center gap-2 rounded-md px-3 text-[0.8125rem]",
                  p.id === activeId && "tx-rail-link--recent",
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
        <Button variant="ghost" className="tx-rail-link w-full justify-start" onClick={onSignOut}>
          <LogOut size={15} aria-hidden="true" /> Sign out
        </Button>
      </div>
    </div>
  );
}
