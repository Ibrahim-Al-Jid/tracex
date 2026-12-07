import { useEffect, useRef, useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";
import { Link } from "react-router";
import { LogOut, Settings2 } from "lucide-react";
import { useSession } from "../auth/session";
import { applyTheme, readTheme, type Theme } from "./theme";
import { cn } from "../../lib/utils";

/**
 * Who you are signed in as, and the two things you might want from here. The rail had a bare Sign out
 * button and no way to see which account you were in; the account id was only ever visible in a request log.
 */
export function AccountMenu({ onSignOut }: { onSignOut: () => void }) {
  const { account_id } = useSession();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const [theme, setTheme] = useState<Theme>(() => readTheme());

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
        className="tx-rail-link flex min-h-9 w-full items-center gap-2 rounded-md px-3 text-sm"
      >
        <span aria-hidden="true" className="grid size-6 shrink-0 place-items-center rounded-full bg-accent/15 text-xs font-semibold text-accent">
          {account_id.slice(0, 2).toUpperCase()}
        </span>
        <span className="truncate">Account</span>
      </button>

      {open && (
        <div role="menu" aria-label="Account" className="tx-panel absolute bottom-full left-0 z-20 mb-2 w-60 p-1">
          <p className="border-b border-border px-3 py-2 text-xs text-fg-subtle">
            Signed in as <span className="font-mono text-fg-muted">{account_id}</span>
          </p>
          <div className="flex items-center gap-1 border-b border-border px-3 py-2" role="group" aria-label="Appearance">
            <span className="mr-auto text-xs text-fg-subtle">Appearance</span>
            {([
              ["system", "System", Monitor],
              ["light", "Light", Sun],
              ["dark", "Dark", Moon],
            ] as const).map(([value, label, Icon]) => (
              <button
                key={value}
                type="button"
                aria-pressed={theme === value}
                title={label}
                onClick={() => {
                  setTheme(value);
                  applyTheme(value);
                }}
                className={cn(
                  "grid size-7 place-items-center rounded-md text-fg-muted hover:bg-surface-hover hover:text-fg",
                  theme === value && "bg-surface-hover text-fg",
                )}
              >
                <Icon size={14} aria-hidden="true" />
                <span className="sr-only">{label}</span>
              </button>
            ))}
          </div>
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
