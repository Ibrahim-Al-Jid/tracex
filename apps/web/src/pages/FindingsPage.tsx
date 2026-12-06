// Owner 2, B3: the findings list of one review (REQ-010). It reads the review's own route with the cursor the API
// returned; nothing here re-derives a severity, a priority or a validation state.
import { ChevronRight, FileCode2, FileSearch } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { Finding } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Label } from "../components/ui/label";
import { ReviewSelector, useSelectedReview } from "../features/findings/ReviewSelector";
import { useFindings } from "../features/findings/hooks";
import { FindingTitle } from "../features/reviews/FindingTitle";
import { locatorText } from "../features/reviews/locator";
import { useProject } from "../features/projects/hooks";
import { describeError } from "../lib/errors";
import { ProjectTabs } from "../features/projects/ProjectTabs";

const severityTone: Record<string, BadgeTone> = {
  critical: "danger", high: "danger", medium: "warn", low: "info", informational: "neutral", unassessed: "neutral",
};
const priorityTone: Record<string, BadgeTone> = { P0: "danger", P1: "danger", P2: "warn", P3: "neutral", excluded: "neutral" };
const validationTone: Record<string, BadgeTone> = { validated: "ok", needs_review: "warn", rejected: "neutral" };

const LIVE = new Set(["queued", "running"]);

/** The review's validation states, as the API declares them; `needs_review` is the one a person still has to decide. */
const FILTERS = [
  { value: "all", label: "All findings" },
  { value: "needs_review", label: "Needs review" },
  { value: "validated", label: "Validated" },
  { value: "rejected", label: "Rejected" },
] as const;
type Filter = (typeof FILTERS)[number]["value"];

function FindingCard({ finding, projectId, scanId }: { finding: Finding; projectId: string; scanId: string }) {
  const where = finding.evidence[0]?.locator;
  return (
    <li className="rounded-lg border border-border bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2">
            <Badge tone={severityTone[finding.severity] ?? "neutral"}>{finding.severity}</Badge>
            <Link
              to={`/projects/${projectId}/findings/${finding.finding_id}?review=${encodeURIComponent(scanId)}`}
              className="inline-flex min-h-6 items-center text-sm font-medium text-accent underline hover:opacity-80"
            >
              <FindingTitle weaknessId={finding.weakness_id} />
            </Link>
            <Badge tone={validationTone[finding.validation_state] ?? "neutral"}>
              {finding.validation_state === "needs_review" ? "Needs review" : finding.validation_state}
            </Badge>
            <Badge tone={priorityTone[finding.priority] ?? "neutral"}>{finding.priority}</Badge>
          </p>
          {/* Where the check looked: the first evidence row's locator, read the way a person would say it. */}
          {where !== undefined && (
            <p className="mt-1 flex items-center gap-2 font-mono text-xs text-fg-muted">
              <FileCode2 size={13} aria-hidden="true" className="shrink-0 text-fg-subtle" />
              <span className="break-all">{locatorText(where)}</span>
            </p>
          )}
        </div>
        <span className="text-[0.6875rem] tracking-wide text-fg-subtle uppercase">{finding.observation_state.replace("_", " ")}</span>
      </div>
      {/* The registry key and the counts stay in secondary text, so nothing is lost and nothing has to be decoded. */}
      <p className="mt-2 flex flex-wrap items-center gap-2 text-[0.6875rem] text-fg-subtle">
        <span className="font-mono">{finding.weakness_id}</span>
        <span aria-hidden="true">·</span>
        <span>{finding.evidence.length} {finding.evidence.length === 1 ? "evidence entry" : "evidence entries"}</span>
        {finding.confidence !== null && (
          <>
            <span aria-hidden="true">·</span>
            <span>{finding.confidence} confidence</span>
          </>
        )}
      </p>
    </li>
  );
}

export function FindingsPage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const { scans, items, scanId, choose } = useSelectedReview(projectId);
  const findings = useFindings(projectId, scanId);
  const [filter, setFilter] = useState<Filter>("all");

  const loaded = findings.data?.pages.flatMap((p) => p.items) ?? [];
  const rows = filter === "all" ? loaded : loaded.filter((f) => f.validation_state === filter);
  const reviewState = findings.data?.pages[0]?.scan_state ?? "";

  return (
    <section aria-labelledby="findings-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Findings</span>
      </nav>

      <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="findings-h" className="text-2xl font-semibold tracking-tight">Findings</h1>
          <p className="mt-1 text-xs text-fg-subtle">
            {scanId === ""
              ? "No review to read yet."
              // The list is read one page at a time and the API sends no total, so this counts what is loaded.
              : `Review ${scanId} · ${rows.length} ${rows.length === 1 ? "finding" : "findings"}${findings.hasNextPage ? " so far" : ""}`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {scanId !== "" && (
            <Link to={`/projects/${projectId}/evidence?review=${encodeURIComponent(scanId)}`} className="inline-flex min-h-6 items-center text-xs text-fg-muted underline hover:text-fg">
              Open the evidence explorer
            </Link>
          )}
          {items.length > 0 && <ReviewSelector scans={items} value={scanId} onChange={choose} />}
        </div>
      </div>

      <ProjectTabs projectId={projectId} />

      {scans.isError && <p role="alert" className="mt-4 text-sm text-danger">{describeError(scans.error)}</p>}

      {scans.isSuccess && items.length === 0 && (
        <div className="mt-6 rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
          <FileSearch size={22} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">This project has no reviews yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">
            A review reads one snapshot and produces the findings this screen lists.
          </p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      {scanId !== "" && (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          <Label htmlFor="finding-filter" className="mb-0">Show</Label>
          <select
            id="finding-filter"
            value={filter}
            onChange={(e) => setFilter(e.target.value as Filter)}
            className="h-8 rounded-md border border-border-control bg-surface px-2 text-xs text-fg"
          >
            {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
          </select>
          {filter !== "all" && <span className="text-xs text-fg-subtle">The filter covers the findings loaded so far.</span>}
        </div>
      )}

      {scanId !== "" && findings.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading findings…</p>}

      {findings.isError && (
        <div role="alert" className="mt-4 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(findings.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void findings.refetch()}>Try again</Button>
        </div>
      )}

      {scanId !== "" && findings.isSuccess && rows.length === 0 && (
        <p className="mt-4 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
          {LIVE.has(reviewState)
            ? "This review is still running. Findings appear here when it finishes."
            : filter !== "all"
              ? "No finding of this review has that validation state."
              : "This review has no findings."}
        </p>
      )}

      {rows.length > 0 && (
        <ul className="mt-4 space-y-3">
          {rows.map((f) => <FindingCard key={f.finding_id} finding={f} projectId={projectId} scanId={scanId} />)}
        </ul>
      )}

      {findings.hasNextPage && (
        <Button
          variant="outline"
          size="sm"
          className="mt-4"
          disabled={findings.isFetchingNextPage}
          onClick={() => void findings.fetchNextPage()}
        >
          {findings.isFetchingNextPage ? "Loading…" : "Load more findings"}
        </Button>
      )}
    </section>
  );
}
