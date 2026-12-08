// Owner 2, B4: settings is three things, each at its own address, so a link can point at one of them and the back
// button means what it says. The nav here is the same shape as the project's, because it is the same idea.
import { Link, Outlet, useLocation } from "react-router";
import { PageHeader } from "../../shared/ui/data-display/page-header";
import { cn } from "../../shared/utilities/utils";

const SECTIONS = [
  { key: "github", label: "GitHub" },
  { key: "models", label: "Models" },
  { key: "code-sharing", label: "Code sharing" },
  { key: "appearance", label: "Appearance" },
] as const;

export function SettingsLayout() {
  const { pathname } = useLocation();

  return (
    <section aria-labelledby="settings-h">
      <PageHeader
        title="Settings"
        titleId="settings-h"
        meta="Account connections, models, privacy and appearance."
      />

      <nav aria-label="Settings sections" className="mt-4 border-b border-border">
        <ul className="-mb-px flex flex-wrap gap-1">
          {SECTIONS.map((s) => {
            const active = pathname === `/settings/${s.key}`;
            return (
              <li key={s.key}>
                <Link
                  to={`/settings/${s.key}`}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "inline-flex min-h-8 items-center rounded-t-md border-b-2 px-3 text-sm",
                    active ? "border-accent font-medium text-fg" : "border-transparent text-fg-muted hover:border-border-strong hover:text-fg",
                  )}
                >
                  {s.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="mt-5">
        <Outlet />
      </div>
    </section>
  );
}
