import { Label } from "../../../shared/ui/forms/label";

/** The states a reader can filter by, as the API declares them. "All findings" is the default, so nothing is hidden. */
export const FINDING_FILTERS = [
  { value: "all", label: "All findings" },
  { value: "needs_review", label: "Needs review" },
  { value: "validated", label: "Validated" },
  { value: "rejected", label: "Rejected" },
] as const;
export type FindingFilter = (typeof FINDING_FILTERS)[number]["value"];

export function FindingsFilters({ filter, severity, check, file, severities, checks, narrowed, setParam, resetFilters }: {
  filter: FindingFilter;
  severity: string;
  check: string;
  file: string;
  severities: string[];
  checks: string[];
  narrowed: boolean;
  setParam: (key: string, value: string) => void;
  resetFilters: () => void;
}) {
  return (
        <div className="flex flex-wrap items-end gap-2">
          <div>
            <Label htmlFor="findings-filter" className="mb-0">Show</Label>
            <select
              id="findings-filter"
              value={filter}
              onChange={(e) => setParam("show", e.target.value === "all" ? "" : e.target.value)}
              className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
            >
              {FINDING_FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </div>
          <div>
            <Label htmlFor="findings-severity" className="mb-0">Severity</Label>
            <select
              id="findings-severity"
              value={severity}
              onChange={(e) => setParam("severity", e.target.value)}
              className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
            >
              <option value="">Any severity</option>
              {severities.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </div>
          <div>
            <Label htmlFor="findings-check" className="mb-0">Check</Label>
            <select
              id="findings-check"
              value={check}
              onChange={(e) => setParam("check", e.target.value)}
              className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
            >
              <option value="">Any check</option>
              {checks.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </div>
          <div>
            <Label htmlFor="findings-file" className="mb-0">File</Label>
            <input
              id="findings-file"
              type="search"
              value={file}
              onChange={(e) => setParam("file", e.target.value)}
              placeholder="path"
              className="h-8 w-36 rounded-md border border-border-control bg-surface px-2 font-mono text-xs text-fg"
            />
          </div>
          {narrowed && (
            <button
              type="button"
              onClick={resetFilters}
              className="inline-flex h-8 items-center rounded-md px-2 text-xs text-fg-muted underline hover:text-fg"
            >
              Reset filters
            </button>
          )}
        </div>
  );
}
