import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { LogOut, Settings2, UserRound } from "lucide-react";
import { useSession } from "../auth/session";
import { AppearanceToggle } from "./AppearanceToggle";
import { cn } from "../../lib/utils";

/**
 * Who you are signed in as, and the two things you might want from here. The rail had a bare Sign out
 * button and no way to see which account you were in; the account id was only ever visible in a request log.
 * Compact is the collapsed rail: the initials stay, and the name stays in the document for a screen reader.
 */
export function AccountMenu({ onSignOut, compact = false }: { onSignOut: () => void; compact?: boolean }) {
  const { account_id } = useSession();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((was) => !was)}
        title={compact ? "Account" : undefined}
        className={cn("tx-rail-link flex min-h-9 w-full items-center gap-2 rounded-md px-3 text-sm", compact && "justify-center px-0")}
      >
        <span aria-hidden="true" className="grid size-6 shrink-0 place-items-center rounded-full bg-accent/15 text-xs font-semibold text-accent">
          {account_id.slice(0, 2).toUpperCase()}
        </span>
        <span className={cn("truncate", compact && "sr-only")}>Account</span>
      </button>

      {open && (
        <div role="menu" aria-label="Account" className="tx-panel absolute bottom-full left-0 z-20 mb-2 w-60 p-1">
          <p className="border-b border-border px-3 py-2 text-xs text-fg-subtle">
            Signed in as <span className="font-mono text-fg-muted">{account_id}</span>
          </p>
          <div className="flex items-center gap-1 border-b border-border px-3 py-2">
            <span className="mr-auto text-xs text-fg-subtle">Appearance</span>
            <AppearanceToggle compact />
          </div>
          <Link
            role="menuitem"
            to="/profile"
            onClick={() => setOpen(false)}
            className={cn("tx-rail-link flex min-h-9 items-center gap-2 rounded-md px-3 text-sm")}
          >
            <UserRound size={16} aria-hidden="true" /> Profile
          </Link>
          <Link
            role="menuitem"
            to="/settings"
            onClick={() => setOpen(false)}
            className={cn("tx-rail-link flex min-h-9 items-center gap-2 rounded-md px-3 text-sm")}
          >
            <Settings2 size={16} aria-hidden="true" /> Settings
          </Link>
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              onSignOut();
            }}
            className="tx-rail-link flex min-h-9 w-full items-center gap-2 rounded-md px-3 text-sm"
          >
            <LogOut size={16} aria-hidden="true" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
