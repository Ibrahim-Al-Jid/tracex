import { useSearchParams } from "react-router";
import type { Scan } from "../../../shared/api/client";
import { Label } from "../../../shared/ui/forms/label";
import { formatDate } from "../../../shared/utilities/date";
import { useScans } from "../execution/hooks";

/**
 * The review a reader is looking at. It lives in the URL (`?review=<scan id>`) so a screen can be linked, reloaded and
 * handed to someone else, and so the findings and evidence screens read the same review.
 *
 * With no choice in the URL the newest finished review is used: a review that is still running has nothing to read yet.
 */
export function newestReview<T extends Pick<Scan, "state">>(items: T[]): T | undefined {
  return items.find((s) => s.state === "completed" || s.state === "partial") ?? items[0];
}

export function useSelectedReview(projectId: string) {
  const scans = useScans(projectId);
  const [params, setParams] = useSearchParams();
  const chosen = params.get("review");
  const items = scans.data?.items ?? [];
  const fallback = newestReview(items);
  const scanId = chosen ?? fallback?.scan_id ?? "";

  const choose = (id: string) => {
    const next = new URLSearchParams(params);
    next.set("review", id);
    // An evidence record belongs to the previous review, so close it when the selection changes.
    next.delete("evidence");
    // A review switch is not a place in the history: Back should leave the screen, not walk back through choices.
    setParams(next, { replace: true });
  };

  return { scans, items, scanId, choose };
}

/** How a review reads in a list: newest first, so the first one is the latest, and the rest are dated by their end. */
export function reviewLabel(scan: Scan, index: number): string {
  if (index === 0) return `Latest review · ${scan.state}`;
  if (scan.ended_at !== null && scan.ended_at !== undefined && scan.ended_at !== "") {
    return `Review of ${formatDate(scan.ended_at)} · ${scan.state}`;
  }
  return `Review · ${scan.state}`;
}

/** A native select: the platform gives it the keyboard, the announcement and the phone behaviour for free. */
export function ReviewSelector({ scans, value, onChange }: { scans: Scan[]; value: string; onChange: (scanId: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Label htmlFor="review-select" className="mb-0">Review</Label>
      <select
        id="review-select"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 max-w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg"
      >
        {scans.length === 0 && <option value="">No reviews yet</option>}
        {scans.map((s, i) => (
          // Named the way a person names a review: the newest is "Latest review", the rest by when they ended. The id is
          // the option's value, never its label, because a UUID in a list is not a name.
          <option key={s.scan_id} value={s.scan_id}>{reviewLabel(s, i)}</option>
        ))}
      </select>
    </div>
  );
}
