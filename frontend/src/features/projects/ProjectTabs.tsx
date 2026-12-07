// Owner 2, M2: the sections of one project, in one nav shared by every project screen, so the way between them is the
// same on all of them and the address always says where you are.
import { Link, useLocation } from "react-router";
import { cn } from "../../lib/utils";

/** The sections a project has today. A section is added here once, and every project screen shows it. */
const SECTIONS = [
  { key: "overview", label: "Overview" },
  { key: "reviews", label: "Reviews" },
  { key: "results", label: "Results" },
  { key: "evidence", label: "Evidence" },
  { key: "coverage", label: "Coverage and files" },
] as const;

export function ProjectTabs({ projectId }: { projectId: string }) {
  const { pathname } = useLocation();
  const base = `/projects/${projectId}`;

  /**
   * Which section the address is in. One review's results live under Findings (they are that section's subject), while
   * the history of reviews is the Reviews section; the distinction is the address, so it is read here rather than
   * guessed by prefix matching, which would mark nothing at all on a results screen.
   */
  const isActive = (key: string): boolean => {
    // Results are one review's report and findings; the history of reviews is its own section.
    if (key === "results") {
      return pathname === `${base}/results` || pathname.startsWith(`${base}/reviews/`) || pathname.startsWith(`${base}/findings/`);
    }
    if (key === "reviews") return pathname === `${base}/reviews` || pathname.startsWith(`${base}/scans/`);
    if (key === "overview" && pathname === `${base}/intake`) return true;
    return pathname === `${base}/${key}` || pathname.startsWith(`${base}/${key}/`);
  };

  return (
    <nav aria-label="Project sections" className="tx-project-tabs mt-4 border-b border-border">
      <ul className="-mb-px flex flex-wrap gap-1">
        {SECTIONS.map((s) => {
          const active = isActive(s.key);
          return (
            <li key={s.key}>
              <Link
                to={`${base}/${s.key}`}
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
  );
}
