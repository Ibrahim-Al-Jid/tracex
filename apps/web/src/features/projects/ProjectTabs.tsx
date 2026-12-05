// Owner 2, M2: the sections of one project, in one nav shared by every project screen, so the way between them is the
// same on all of them and the address always says where you are.
import { NavLink } from "react-router";
import { cn } from "../../lib/utils";

/** The sections a project has today. A section is added here once, and every project screen shows it. */
const SECTIONS = [
  { key: "overview", label: "Overview" },
  { key: "reviews", label: "Reviews" },
  { key: "findings", label: "Findings" },
  { key: "evidence", label: "Evidence" },
  { key: "inventory", label: "Inventory" },
] as const;

export function ProjectTabs({ projectId }: { projectId: string }) {
  return (
    <nav aria-label="Project sections" className="mt-4 border-b border-border">
      <ul className="-mb-px flex flex-wrap gap-1">
        {SECTIONS.map((s) => (
          <li key={s.key}>
            <NavLink
              to={`/projects/${projectId}/${s.key}`}
              className={({ isActive }) =>
                cn(
                  "inline-flex min-h-8 items-center rounded-t-md border-b-2 px-3 text-sm",
                  isActive
                    ? "border-accent font-medium text-fg"
                    : "border-transparent text-fg-muted hover:border-border-strong hover:text-fg",
                )
              }
            >
              {s.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
