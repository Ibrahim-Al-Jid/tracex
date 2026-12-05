import { useSearchParams } from "react-router";
import type { Scan } from "../../api/client";
import { Label } from "../../components/ui/label";
import { useScans } from "../scans/hooks";

/**
 * The review a reader is looking at. It lives in the URL (`?review=<scan id>`) so a screen can be linked, reloaded and
 * handed to someone else, and so the findings and evidence screens read the same review.
 *
 * With no choice in the URL the newest finished review is used: a review that is still running has nothing to read yet.
 */
export function useSelectedReview(projectId: string) {
  const scans = useScans(projectId);
  const [params, setParams] = useSearchParams();
  const chosen = params.get("review");
  const items = scans.data?.items ?? [];
  const fallback = items.find((s) => s.state === "completed" || s.state === "partial") ?? items[0];
  const scanId = chosen ?? fallback?.scan_id ?? "";

  const choose = (id: string) => {
    const next = new URLSearchParams(params);
    next.set("review", id);
    // A review switch is not a place in the history: Back should leave the screen, not walk back through choices.
    setParams(next, { replace: true });
  };

  return { scans, items, scanId, choose };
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
        className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
      >
        {scans.length === 0 && <option value="">No reviews yet</option>}
        {scans.map((s) => (
          <option key={s.scan_id} value={s.scan_id}>{s.scan_id} · {s.state}</option>
        ))}
      </select>
    </div>
  );
}
