// One review row, wherever a review is listed: the project overview's panel and the reviews page draw the same row, so a
// review is named the same way, opens the same screen, and offers the same two actions in both places.
import { Link, useNavigate } from "react-router";
import type { Scan } from "../../../shared/api/client";
import { Badge, type BadgeTone } from "../../../shared/ui/data-display/badge";
import { formatDate } from "../../../shared/utilities/date";

export const runTone: Record<string, BadgeTone> = {
  queued: "neutral",
  running: "info",
  completed: "ok",
  partial: "warn",
  failed: "danger",
  cancelled: "neutral",
};

/** A finished review opens its results; one that is still going or stopped opens its own screen. */
export function reviewOpens(projectId: string, scan: Scan): string {
  const finished = scan.state === "completed" || scan.state === "partial";
  return finished ? `/projects/${projectId}/reviews/${scan.scan_id}` : `/projects/${projectId}/scans/${scan.scan_id}`;
}

export function ReviewTable({ projectId, scans, label }: { projectId: string; scans: Scan[]; label: string }) {
  const navigate = useNavigate();
  return (
    <table className="tx-data-table w-full text-left text-sm">
      <caption className="sr-only">{label}</caption>
      <thead>
        <tr>
          <th scope="col">When</th>
          <th scope="col">State</th>
          {/* The message is the first thing to go when there is no room: the date and the state still name the review. */}
          <th scope="col" className="hidden sm:table-cell">Review</th>
          <th scope="col">
            <span className="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {scans.map((scan) => {
          const opens = reviewOpens(projectId, scan);
          const finished = scan.state === "completed" || scan.state === "partial";
          return (
            <tr key={scan.scan_id} className="cursor-pointer border-t border-border hover:bg-surface-2" onClick={() => navigate(opens)}>
              {/* A review is named by when it ran, not by its id: the id is in the address the row opens. */}
              <td className="whitespace-nowrap px-4 py-3 text-fg-muted">{scan.ended_at !== null ? formatDate(scan.ended_at) : "In progress"}</td>
              <td className="px-4 py-3">
                <Badge tone={runTone[scan.state] ?? "neutral"}>{scan.state}</Badge>
              </td>
              <td className="hidden px-4 py-3 text-fg sm:table-cell">{scan.message}</td>
              <td className="whitespace-nowrap px-4 py-3 text-right">
                {/* The row opens on a click; these are the controls a keyboard reaches, so they stop the row's own
                    handler from firing a second navigation. */}
                <span className="inline-flex items-center gap-3" onClick={(event) => event.stopPropagation()}>
                  <Link to={`/projects/${projectId}/scans/${scan.scan_id}`} aria-label={`Open review ${scan.scan_id}`} className="text-fg-muted hover:text-fg">
                    Open
                  </Link>
                  {finished && (
                    <Link to={opens} aria-label={`Results of review ${scan.scan_id}`} className="text-accent hover:underline">
                      Results
                    </Link>
                  )}
                </span>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
