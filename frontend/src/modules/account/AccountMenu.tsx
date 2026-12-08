import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { LogOut, Settings2, UserRound } from "lucide-react";
import { useSession } from "../authentication/session";
import { useAccount } from "./hooks";
import { cn } from "../../shared/utilities/utils";

/**
 * Who you are signed in as, and the two things you might want from here. The rail had a bare Sign out
 * button and no way to see which account you were in; the account id was only ever visible in a request log.
 * Compact is the collapsed rail: the initials stay, and the name stays in the document for a screen reader.
 */
export function AccountMenu({ onSignOut, compact = false }: { onSignOut: () => void; compact?: boolean }) {
  const { account_id } = useSession();
  const { data: account } = useAccount();
  const email = account?.email;
  const name = account?.name?.trim();
  const username = account?.username?.trim();
  const label = username || (name?.toLowerCase() !== email?.toLowerCase() ? name : undefined);
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const focusMenuOnOpen = useRef(false);

  useEffect(() => {
    if (!open || !focusMenuOnOpen.current) return;
    focusMenuOnOpen.current = false;
    menu.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        if (root.current?.contains(document.activeElement)) trigger.current?.focus();
      }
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
        ref={trigger}
        type="button"
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={(event) => {
          focusMenuOnOpen.current = event.detail === 0;
          setOpen((was) => !was);
        }}
        onKeyDown={(event) => {
          if (event.key !== "ArrowDown") return;
          event.preventDefault();
          if (open) menu.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
          else {
            focusMenuOnOpen.current = true;
            setOpen(true);
          }
        }}
        title={compact ? "Account" : undefined}
        className={cn("tx-rail-link flex min-h-9 w-full items-center gap-2 rounded-md px-3 text-sm", compact && "justify-center px-0")}
      >
        <span aria-hidden="true" className="grid size-6 shrink-0 place-items-center rounded-full bg-accent/15 text-xs font-semibold text-accent">
          {(label || email || account_id || "Account").slice(0, 2).toUpperCase()}
        </span>
        <span className={cn("truncate", compact && "sr-only")}>Account</span>
      </button>

      {open && (
        <div ref={menu} role="menu" aria-label="Account" className="tx-panel absolute bottom-full left-0 z-20 mb-2 w-60 p-1"
          onKeyDown={(event) => {
            const items = Array.from(menu.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
            const current = items.findIndex((item) => item === document.activeElement);
            let next: number;
            if (event.key === "ArrowDown") next = (current + 1) % items.length;
            else if (event.key === "ArrowUp") next = (current + items.length - 1) % items.length;
            else if (event.key === "Home") next = 0;
            else if (event.key === "End") next = items.length - 1;
            else return;
            event.preventDefault();
            items[next]?.focus();
          }}>
          {account && <div className="border-b border-border px-3 py-2 [overflow-wrap:anywhere]">
            <p className="text-sm font-medium">{label || "Account"}</p>
            <p className="text-xs text-fg-muted">{email}</p>
          </div>}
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
