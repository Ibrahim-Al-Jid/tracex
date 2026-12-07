import { useQueryClient } from "@tanstack/react-query";
import { Menu } from "lucide-react";
import { useEffect, useState } from "react";
import { Outlet, useNavigate } from "react-router";
import { logout } from "../api/client";
import { BrandMark } from "../components/BrandMark";
import { Button } from "../components/ui/button";
import { Dialog } from "../components/ui/dialog";
import { CommandPalette } from "../features/search/CommandPalette";
import { useApiClient } from "../hooks/useApiClient";
import { cn } from "../lib/utils";
import { RouteTransition } from "./RouteTransition";
import { SidebarContent } from "./Sidebar";
import { readRailCollapsed, writeRailCollapsed } from "./rail-state";
import "./workspace.css";

export function AppLayout() {
  const client = useApiClient();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [railCollapsed, setRailCollapsed] = useState(readRailCollapsed);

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
    <div className="tx-shell--workspace min-h-dvh bg-canvas text-fg">
      <a href="#main" className="skip-link">Skip to content</a>

      <aside className={cn("tx-rail fixed inset-y-0 left-0 z-30 hidden border-r md:block", railCollapsed ? "w-16" : "w-60")}>
        <SidebarContent
          collapsed={railCollapsed}
          onToggleRail={toggleRail}
          onOpenSearch={() => setSearchOpen(true)}
          onSignOut={() => void signOut()}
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
          <span className="flex items-center gap-2 text-sm font-semibold tracking-tight"><BrandMark size={18} /> TraceX</span>
        </header>

        <main id="main" tabIndex={-1} className="mx-auto w-full max-w-[82rem] px-4 py-7 md:px-8 md:py-8">
          <RouteTransition>
            <Outlet />
          </RouteTransition>
        </main>
      </div>

      <Dialog open={drawerOpen} onClose={() => setDrawerOpen(false)} labelledBy="mobile-nav-h" variant="drawer">
        <div id="mobile-nav">
          <h2 id="mobile-nav-h" className="sr-only">Navigation</h2>
          <SidebarContent
            onNavigate={() => setDrawerOpen(false)}
            onOpenSearch={() => { setDrawerOpen(false); setSearchOpen(true); }}
            onSignOut={() => void signOut()}
          />
        </div>
      </Dialog>

      <CommandPalette open={searchOpen} onOpenChange={setSearchOpen} />
    </div>
  );
}
