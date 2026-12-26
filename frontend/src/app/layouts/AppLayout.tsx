import { useQueryClient } from "@tanstack/react-query";
import { Menu, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Outlet, useMatch, useNavigate, useSearchParams } from "react-router";
import { logout } from "../../modules/authentication";
import { type Project } from "../../modules/projects";
import { BrandMark } from "../../shared/ui/data-display/brand-mark";
import { Button } from "../../shared/ui/forms/button";
import { Dialog } from "../../shared/ui/overlays/dialog";
import { CommandPalette } from "../navigation/CommandPalette";
import { WorkspaceTitle } from "../router/PageTitle";
import { useSession } from "../../modules/authentication";
import { ProjectForm } from "../../modules/projects";
import { ProjectLifecycle } from "../../modules/projects";
import { useApiClient } from "../../shared/api/useApiClient";
import { cn } from "../../shared/utilities/utils";
import { SidebarContent } from "../navigation/Sidebar";
import { readRailCollapsed, writeRailCollapsed } from "../navigation/rail-state";

export function AppLayout() {
  const client = useApiClient();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const activeProject = useMatch("/projects/:projectId/*");
  const [params, setParams] = useSearchParams();
  const newProjectInput = params.get("new");
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<Project | null>(null);
  const { account_id } = useSession();
  const pinKey = `tracex-pinned-projects:${account_id}`;
  const [pinnedProjects, setPinnedProjects] = useState<string[]>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(pinKey) ?? "[]");
      return Array.isArray(saved) ? saved.filter((id): id is string => typeof id === "string") : [];
    } catch { return []; }
  });
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [railCollapsed, setRailCollapsed] = useState(readRailCollapsed);

  const pinProject = (id: string) => {
    const next = pinnedProjects.includes(id) ? pinnedProjects.filter((item) => item !== id) : [...pinnedProjects, id];
    setPinnedProjects(next);
    try { localStorage.setItem(pinKey, JSON.stringify(next)); } catch { /* Pins work for this session. */ }
  };
  const closeCreate = () => {
    setCreating(false);
    if (params.has("new")) {
      const next = new URLSearchParams(params);
      next.delete("new");
      setParams(next, { replace: true });
    }
  };

  const toggleRail = () => {
    const next = !railCollapsed;
    setRailCollapsed(next);
    writeRailCollapsed(next);
  };

  const signOut = async () => {
    try { await logout(client); } finally {
      client.reset();
      qc.clear(); // the remote cache never outlives the session
      navigate("/login", { replace: true });
    }
  };

  // One keyboard path to every project, review, finding, file and check, from anywhere in the app.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <>
      <WorkspaceTitle projectId={activeProject?.params.projectId} />
    <div className="tx-shell--workspace min-h-dvh bg-canvas text-fg">
      <a href="#main" className="skip-link">Skip to content</a>

      <aside className={cn("tx-rail fixed inset-y-0 left-0 z-30 hidden border-r md:block", railCollapsed ? "w-16" : "w-60")}>
        <SidebarContent
          collapsed={railCollapsed}
          onToggleRail={toggleRail}
          onSignOut={() => void signOut()}
          onCreateProject={() => setCreating(true)}
          onDeleteProject={setDeleting}
          pinnedProjects={pinnedProjects}
          onPinProject={pinProject}
        />
      </aside>

      <div className={cn("transition-[padding] duration-200 motion-reduce:transition-none", railCollapsed ? "md:pl-16" : "md:pl-60")}>
        <header className="tx-mobile-bar sticky top-0 z-20 flex h-12 items-center gap-2 border-b px-3 backdrop-blur md:hidden">
          <Button
            variant="ghost"
            size="sm"
            aria-label="Open navigation"
            aria-expanded={drawerOpen}
            aria-controls="mobile-nav"
            onClick={() => setDrawerOpen(true)}
          >
            <Menu size={16} aria-hidden="true" />
          </Button>
          <BrandMark size={31} />
          <button type="button" aria-label="Search workspace" className="tx-rail-link ml-auto grid size-9 place-items-center rounded-md"
            onClick={() => setSearchOpen(true)}><Search size={16} aria-hidden="true" /></button>
        </header>

        <div className="tx-workspace-bar hidden min-h-14 items-center justify-end border-b px-6 md:flex lg:px-8">
          <button type="button" className="tx-search-shortcut flex min-h-8 items-center gap-2 px-3 text-sm"
            onClick={() => setSearchOpen(true)}>
            <Search size={14} aria-hidden="true" />
            <span>Search workspace</span>
            <kbd className="rounded border border-border px-1.5 font-mono text-xs" aria-hidden="true">⌘ / Ctrl K</kbd>
          </button>
        </div>

        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[82rem] px-4 py-7 md:px-8 md:py-8">
          <Outlet />
        </main>
      </div>

      <Dialog open={drawerOpen} onClose={() => setDrawerOpen(false)} labelledBy="mobile-nav-h" variant="drawer">
        <div id="mobile-nav">
          <h2 id="mobile-nav-h" className="sr-only">Navigation</h2>
          <SidebarContent
            onNavigate={() => setDrawerOpen(false)}
            onSignOut={() => void signOut()}
            onCreateProject={() => { setDrawerOpen(false); setCreating(true); }}
            onDeleteProject={setDeleting}
            pinnedProjects={pinnedProjects}
            onPinProject={pinProject}
          />
        </div>
      </Dialog>

      <CommandPalette open={searchOpen} onOpenChange={setSearchOpen} />
      {(creating || newProjectInput === "1" || newProjectInput === "source" || newProjectInput === "github") && (
        <ProjectForm initialInput={newProjectInput === "github" ? "github" : "source"} onClose={closeCreate} />
      )}
      {deleting !== null && (
        <ProjectLifecycle key={deleting.id} projectId={deleting.id} state={deleting.state} name={deleting.name}
          confirmationOnly onCancel={() => setDeleting(null)} onDeleted={() => {
            if (activeProject?.params.projectId === deleting.id) void navigate(`/projects/${deleting.id}/overview`, { replace: true });
            setDeleting(null);
          }} />
      )}
    </div>
    </>
  );
}
