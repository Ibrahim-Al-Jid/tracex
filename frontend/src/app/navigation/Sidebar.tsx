import { Ellipsis, Folder, FolderKanban, GitBranch, House, Network, PanelLeftClose, PanelLeftOpen, Pin, Plus, Settings2, Trash2 } from "lucide-react";
import { useId, useState } from "react";
import type { Project } from "../../modules/projects";
import { Link, NavLink, useLocation, useMatch } from "react-router";
import { BrandMark } from "../../shared/ui/data-display/brand-mark";
import { AccountMenu } from "../../modules/account";
import { useProjects } from "../../modules/projects";
import { cn } from "../../shared/utilities/utils";

function NavRow({
  to,
  icon: Icon,
  children,
  name,
  collapsed,
  onNavigate,
}: {
  to: string;
  icon: typeof FolderKanban;
  children: string;
  /** The accessible name, when the visible label alone would repeat another link's name. */
  name?: string;
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  const { pathname } = useLocation();
  const active = pathname === to
    || (to === "/models" && pathname === "/settings/models")
    || (to === "/settings" && pathname.startsWith("/settings/") && pathname !== "/settings/models");
  return (
    <Link
      to={to}
      aria-label={name}
      aria-current={active ? "page" : undefined}
      onClick={onNavigate}
      title={collapsed ? children : undefined}
      className={
        cn(
          "tx-rail-link flex min-h-10 items-center gap-2.5 rounded-md px-3 text-sm",
          collapsed && "justify-center px-0",
          active && "tx-rail-link--active",
        )
      }
    >
      <Icon size={16} aria-hidden="true" className="shrink-0" />
      {/* The name stays in the document in both widths, so a link never loses its accessible name to a width. */}
      <span className={cn(collapsed && "sr-only")}>{children}</span>
    </Link>
  );
}

/**
 * The navigation rail. Shared by the desktop rail and the mobile drawer so the two never drift.
 *
 * The collapsed rail keeps the add action accessible and gives project names the space of the expanded rail.
 */
export function SidebarContent({
  onNavigate,
  onSignOut,
  onCreateProject,
  onDeleteProject,
  pinnedProjects,
  onPinProject,
  collapsed = false,
  onToggleRail,
}: {
  onNavigate?: () => void;
  onSignOut: () => void;
  onCreateProject: () => void;
  onDeleteProject: (project: Project) => void;
  pinnedProjects: readonly string[];
  onPinProject: (id: string) => void;
  collapsed?: boolean;
  onToggleRail?: () => void;
}) {
  const projects = useProjects();
  const match = useMatch("/projects/:projectId/*");
  const activeId = match?.params.projectId ?? null;
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const idPrefix = useId();
  const recent = (projects.data?.items ?? []).filter((p) => p.state === "active")
    .sort((a, b) => Number(pinnedProjects.includes(b.id)) - Number(pinnedProjects.includes(a.id))
      || b.created_at.localeCompare(a.created_at));

  return (
    <div className={cn("tx-rail-content flex h-full flex-col py-4", collapsed ? "px-2" : "px-3.5")}>
      <div className={cn("flex items-center gap-2.5 border-b border-border pb-3", collapsed ? "justify-center px-0" : "px-2")}>
        <BrandMark size={collapsed ? 29 : 37} />
        {!collapsed && <span className="text-lg font-semibold tracking-tight" aria-hidden="true">TraceX</span>}
      </div>

      <nav aria-label="Primary" className="mt-3 space-y-1">
        <NavRow to="/home" icon={House} collapsed={collapsed} onNavigate={onNavigate}>Home</NavRow>
        <NavRow to="/home/projects" icon={FolderKanban} collapsed={collapsed} onNavigate={onNavigate}>Projects</NavRow>
        <NavRow to="/models" icon={Network} collapsed={collapsed} onNavigate={onNavigate}>Models</NavRow>
        <NavRow to="/settings" icon={Settings2} name="Account settings" collapsed={collapsed} onNavigate={onNavigate}>Settings</NavRow>
      </nav>

      <section aria-label="Projects" className="mt-5 flex min-h-0 flex-1 flex-col">
        <div className={cn("flex items-center justify-between px-2", collapsed && "justify-center px-0")}>
          {!collapsed && <h2 className="text-xs font-semibold text-fg-muted">Recent projects</h2>}
          <button type="button" aria-label="Add project" title="Add project" onClick={onCreateProject}
            className="tx-rail-link grid size-9 shrink-0 place-items-center rounded-md">
            <Plus size={20} aria-hidden="true" />
          </button>
        </div>
        {!collapsed && <ul className="mt-0.5 min-h-0 space-y-0.5 overflow-y-auto px-0.5 py-0.5">
          {recent.map((p) => {
            const base = `/projects/${p.id}`;
            const expanded = openMenu === p.id;
            const pinned = pinnedProjects.includes(p.id);
            const actionId = `${idPrefix}-${p.id}`;
            const navigate = () => { setOpenMenu(null); onNavigate?.(); };
            return (
              <li key={p.id} onKeyDown={(event) => { if (event.key === "Escape") setOpenMenu(null); }}>
                <div className={cn("flex items-center rounded-md", p.id === activeId && "tx-rail-link--recent")}>
                  <NavLink to={`${base}/overview`} onClick={navigate}
                    className="tx-rail-link flex min-h-9 min-w-0 flex-1 items-center gap-2 rounded-md px-3 text-sm">
                    <Folder size={14} aria-hidden="true" className="shrink-0" />
                    <span className="truncate">{p.name}</span>
                    {pinned && <Pin size={14} aria-hidden="true" className="shrink-0 text-fg-subtle" />}
                  </NavLink>
                  <button type="button" aria-label={`Actions for ${p.name}`} aria-expanded={expanded}
                    aria-controls={expanded ? actionId : undefined} onClick={() => setOpenMenu(expanded ? null : p.id)}
                    className="tx-rail-link mr-1 grid size-8 shrink-0 place-items-center rounded-md">
                    <Ellipsis size={16} aria-hidden="true" />
                  </button>
                </div>
                {expanded && (
                  <div id={actionId} className="tx-panel ml-3 mt-1 space-y-0.5 p-1">
                    <button type="button" className="tx-rail-link flex min-h-8 w-full items-center gap-2 rounded-md px-2 text-sm"
                      onClick={() => { onPinProject(p.id); setOpenMenu(null); }}>
                      <Pin size={14} aria-hidden="true" /> {pinned ? "Unpin" : "Pin"}
                    </button>
                    <Link to={`${base}/settings`} onClick={navigate} className="tx-rail-link flex min-h-8 items-center gap-2 rounded-md px-2 text-sm">
                      <Settings2 size={14} aria-hidden="true" /> Project settings
                    </Link>
                    <Link to={`${base}/intake`} onClick={navigate} className="tx-rail-link flex min-h-8 items-center gap-2 rounded-md px-2 text-sm">
                      <GitBranch size={14} aria-hidden="true" /> Import from GitHub
                    </Link>
                    <button type="button" className="flex min-h-8 w-full items-center gap-2 rounded-md px-2 text-sm text-danger hover:bg-danger-soft"
                      onClick={() => { navigate(); onDeleteProject(p); }}>
                      <Trash2 size={14} aria-hidden="true" /> Delete project
                    </button>
                  </div>
                )}
              </li>
            );
          })}
          {projects.isSuccess && recent.length === 0 && <li className="px-2 py-1 text-sm text-fg-subtle">No projects yet</li>}
        </ul>}
      </section>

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
