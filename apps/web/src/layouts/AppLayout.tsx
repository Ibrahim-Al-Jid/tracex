import { useQueryClient } from "@tanstack/react-query";
import { NavLink, Outlet, useNavigate } from "react-router";
import { logout } from "../api/client";
import { Button } from "../components/ui/button";
import { useApiClient } from "../hooks/useApiClient";
import { cn } from "../lib/utils";

const link = ({ isActive }: { isActive: boolean }) => cn("rounded px-2 py-1 text-sm", isActive ? "bg-muted font-semibold" : "hover:bg-muted");

export function AppLayout() {
  const client = useApiClient();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const signOut = async () => {
    try { await logout(client); } finally {
      client.reset();
      qc.clear(); // the remote cache never outlives the session
      navigate("/", { replace: true });
    }
  };
  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between border-b border-border px-4 py-2">
        <nav aria-label="Primary" className="flex gap-2">
          <NavLink to="/projects" className={link}>Projects</NavLink>
          <NavLink to="/settings" className={link}>Settings</NavLink>
        </nav>
        <Button variant="outline" onClick={() => void signOut()}>Sign out</Button>
      </header>
      <main className="mx-auto max-w-3xl p-4"><Outlet /></main>
    </div>
  );
}
