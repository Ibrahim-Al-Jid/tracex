import { useState } from "react";
import { Monitor, Moon, Sun } from "lucide-react";
import { cn } from "../../../shared/utilities/utils";
import { applyTheme, readTheme, type Theme } from "../../../design-system/theme";

const CHOICES = [
  ["system", "System", Monitor],
  ["light", "Light", Sun],
  ["dark", "Dark", Moon],
] as const;

/** The three choices, wherever they are offered. One state, one writer. */
export function AppearanceToggle({ className, compact = false }: { className?: string; compact?: boolean }) {
  const [theme, setTheme] = useState<Theme>(() => readTheme());
  return (
    <div className={cn("flex items-center gap-1", className)} role="group" aria-label="Appearance">
      {CHOICES.map(([value, label, Icon]) => (
        <button
          key={value}
          type="button"
          aria-pressed={theme === value}
          onClick={() => {
            setTheme(value);
            applyTheme(value);
          }}
          title={compact ? label : undefined}
          className={cn(
            compact
              ? "grid size-7 place-items-center rounded-md text-fg-muted hover:bg-surface-hover hover:text-fg"
              : "inline-flex min-h-8 items-center gap-1.5 rounded-md px-2.5 text-xs text-fg-muted hover:bg-surface-hover hover:text-fg",
            theme === value && "bg-surface-hover text-fg",
          )}
        >
          <Icon size={14} aria-hidden="true" />
          <span className={compact ? "sr-only" : undefined}>{label}</span>
        </button>
      ))}
    </div>
  );
}
