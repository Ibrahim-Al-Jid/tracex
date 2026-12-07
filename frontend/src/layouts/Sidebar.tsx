import { FolderKanban, FolderPlus, PanelLeftClose, PanelLeftOpen, Search, Settings2 } from "lucide-react";
import { Link, NavLink, useMatch } from "react-router";
import { BrandMark } from "../components/BrandMark";
import { AccountMenu } from "../features/account/AccountMenu";
import { useProjects } from "../features/projects/hooks";
import { cn } from "../lib/utils";

function NavRow({
  to,
  icon: Icon,
  children,
  collapsed,
  onNavigate,
}: {
  to: string;
  icon: typeof FolderKanban;
  children: string;
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  return (
    <NavLink
      to={to}
      onClick={onNavigate}
      title={collapsed ? children : undefined}
      className={({ isActive }) =>
        cn(
          "tx-rail-link flex min-h-10 items-center gap-2.5 rounded-md px-3 text-sm",
          collapsed && "justify-center px-0",
          isActive && "tx-rail-link--active",
        )
      }
    >
      <Icon size={16} aria-hidden="true" className="shrink-0" />
      {/* The name stays in the document in both widths, so a link never loses its accessible name to a width. */}
      <span className={cn(collapsed && "sr-only")}>{children}</span>
    </NavLink>
  );
}

/**
 * The navigation rail. Shared by the desktop rail and the mobile drawer so the two never drift.
 *
 * Collapsed, it is 64px of icons: the marks stay where a reader learned them and the recent projects go, since the
 * projects screen lists them and a list of truncated names in 64px is a list of guesses.
 */
export function SidebarContent({
  onNavigate,
  onOpenSearch,
  onSignOut,
  collapsed = false,
  onToggleRail,
}: {
  onNavigate?: () => void;
  onOpenSearch: () => void;
  onSignOut: () => void;
  collapsed?: boolean;
  onToggleRail?: () => void;
}) {
  const projects = useProjects();
  const match = useMatch("/projects/:projectId/*");
  const activeId = match?.params.projectId ?? null;
  const recent = (projects.data?.items ?? []).slice(0, 6);

  return (
    <div className={cn("tx-rail-content flex h-full flex-col py-4", collapsed ? "px-2" : "px-3.5")}>
      <div className={cn("flex items-center gap-2.5 pt-1.5 pb-3", collapsed ? "justify-center px-0" : "px-2")}>
        <BrandMark size={27} />
        {!collapsed && <span className="tx-wordmark text-xl font-bold tracking-tight" aria-label="TraceX">Trace<span>X</span></span>}
      </div>

      <button
        type="button"
        onClick={onOpenSearch}
        title={collapsed ? "Search" : undefined}
        className={cn(
          "tx-rail-search mt-3 flex h-10 w-full items-center gap-2 rounded-md border text-left text-xs",
          collapsed ? "justify-center px-0" : "px-2.5",
        )}
      >
        <Search size={14} aria-hidden="true" />
        <span className={cn("flex-1", collapsed && "sr-only")}>Search</span>
        {!collapsed && <kbd aria-hidden="true" className="rounded border border-border px-1 py-0.5 font-mono text-xs">{/Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌘K" : "Ctrl K"}</kbd>}
      </button>

      <nav aria-label="Primary" className="mt-5 space-y-1">
        <NavRow to="/projects" icon={FolderKanban} collapsed={collapsed} onNavigate={onNavigate}>Projects</NavRow>
        {/* An action, not a place, so it is a link that never claims to be the current section. */}
        <Link
          to="/projects?new=1"
          onClick={onNavigate}
          title={collapsed ? "New Project" : undefined}
          className={cn("tx-rail-link flex min-h-10 items-center gap-2.5 rounded-md px-3 text-sm", collapsed && "justify-center px-0")}
        >
          <FolderPlus size={16} aria-hidden="true" className="shrink-0" />
          <span className={cn(collapsed && "sr-only")}>New Project</span>
        </Link>
        <NavRow to="/settings" icon={Settings2} collapsed={collapsed} onNavigate={onNavigate}>Settings</NavRow>
      </nav>

      {!collapsed && <div className="mt-7 min-h-0 flex-1 overflow-y-auto">
        <p className="px-2 text-xs font-medium tracking-wider text-fg-subtle uppercase">Recent projects</p>
        <ul className="mt-1 space-y-0.5">
          {recent.map((p) => (
            <li key={p.id}>
              <NavLink
                to={`/projects/${p.id}/overview`}
                onClick={onNavigate}
                className={cn(
                  "tx-rail-link flex min-h-9 items-center gap-2 rounded-md px-3 text-sm",
                  p.id === activeId && "tx-rail-link--recent",
                )}
              >
                <span aria-hidden="true" className={cn("size-1.5 shrink-0 rounded-full", p.state === "active" ? "bg-ok" : "bg-fg-subtle")} />
                <span className="truncate">{p.name}</span>
              </NavLink>
            </li>
          ))}
          {projects.isSuccess && recent.length === 0 && <li className="px-2 py-1 text-sm text-fg-subtle">No projects yet</li>}
        </ul>
      </div>}

      {collapsed && <div className="min-h-0 flex-1" />}

      {onToggleRail !== undefined && (
        <button
          type="button"
          onClick={onToggleRail}
          aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
          aria-pressed={collapsed}
          title={collapsed ? "Expand navigation" : "Collapse navigation"}
          className={cn("tx-rail-link mb-2 flex min-h-9 w-full items-center gap-2 rounded-md px-3 text-sm", collapsed && "justify-center px-0")}
        >
          {collapsed ? <PanelLeftOpen size={16} aria-hidden="true" /> : <PanelLeftClose size={16} aria-hidden="true" />}
          {!collapsed && <span>Collapse</span>}
        </button>
      )}

      <div className={cn("mt-1 border-t border-border pt-3", collapsed && "border-t-0 pt-0")}>
        <AccountMenu onSignOut={onSignOut} compact={collapsed} />
      </div>
    </div>
  );
}
