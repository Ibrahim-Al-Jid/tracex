// Owner 2, M2: the sections of one project, in one nav shared by every project screen, so the way between them is the
// same on all of them and the address always says where you are.
import { Link, useLocation, useParams } from "react-router";
import { cn } from "../../shared/utilities/utils";
import { newestReview, reviewLabel } from "../assessments/history/ReviewSelector";
import { useScans } from "../assessments/execution/hooks";

/** The sections a project has today. A section is added here once, and every project screen shows it. */
const SECTIONS = [
  { key: "overview", label: "Overview" },
  { key: "input", label: "Input" },
  { key: "reviews", label: "Assessments" },
  { key: "results", label: "Findings" },
  { key: "evidence", label: "Evidence" },
  { key: "coverage", label: "Coverage" },
  { key: "settings", label: "Project settings" },
] as const;

export function ProjectTabs({ projectId }: { projectId: string }) {
  const { pathname, search } = useLocation();
  const { scanId } = useParams();
  const base = `/projects/${projectId}`;
  const scans = useScans(projectId);
  const named = new URLSearchParams(search).get("review");
  const items = scans.data?.items ?? [];
  const namedIndex = items.findIndex((review) => review.scan_id === named);
  const selected = scanId ?? (named && (!scans.isSuccess || namedIndex >= 0) ? named : null);
  const context = selected ? `?review=${encodeURIComponent(selected)}` : "";
  const selectedIndex = items.findIndex((review) => review.scan_id === selected);
  const selectedReview = items[selectedIndex];

  /**
   * Where a section's link goes. Results has no page of its own: it is the newest review's results, so the link names
   * that review instead of pointing at a redirect that has to work it out and bounce. While the list loads the redirect
   * is still the answer, and a project with no review yet is sent to the reviews list, which is where /results ends up.
   */
  const hrefFor = (key: string): string => {
    if (key !== "results") return `${base}/${key}${context}`;
    if (selected) return `${base}/reviews/${encodeURIComponent(selected)}`;
    if (!scans.isSuccess) return `${base}/results`;
    const newest = newestReview(scans.data.items);
    return newest ? `${base}/reviews/${newest.scan_id}` : `${base}/reviews`;
  };

  /**
   * Which section the address is in. One review's results live under Findings (they are that section's subject), while
   * the history of reviews is the Reviews section; the distinction is the address, so it is read here rather than
   * guessed by prefix matching, which would mark nothing at all on a results screen.
   */
  const isActive = (key: string): boolean => {
    // Results are one review's report and findings; the history of reviews is its own section.
    if (key === "results") {
      return pathname === `${base}/results` || pathname === `${base}/findings` || pathname.startsWith(`${base}/reviews/`) || pathname.startsWith(`${base}/findings/`);
    }
    if (key === "reviews") return pathname === `${base}/reviews` || pathname.startsWith(`${base}/scans/`);
    if (key === "input" && pathname === `${base}/intake`) return true;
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
                to={hrefFor(s.key)}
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
      {selectedReview && [`${base}/overview`, `${base}/settings`, `${base}/input`, `${base}/intake`].includes(pathname) && (
        <p className="py-2 text-xs text-fg-muted">Selected assessment · {reviewLabel(selectedReview, selectedIndex)}</p>
      )}
    </nav>
  );
}
