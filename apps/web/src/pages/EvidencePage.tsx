// Owner 2, B3: the evidence explorer of one review (REQ-010). Every row is a locator and a content digest the review
// stored; opening one reads it back from its own route, so what is shown is what was stored, not a re-render of it.
import { ChevronRight, Fingerprint } from "lucide-react";
import { useRef } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { ReviewSelector, reviewLabel, useSelectedReview } from "../features/findings/ReviewSelector";
import { useEvidenceRow, useEvidenceRows } from "../features/findings/hooks";
import { locatorText } from "../features/reviews/locator";
import { useProject } from "../features/projects/hooks";
import { describeError } from "../lib/errors";
import { ProjectTabs } from "../features/projects/ProjectTabs";

/**
 * A locator is a free-form object in the contract, so it is printed in the order the review wrote it rather than in an
 * order this screen invents.
 */
export function EvidencePage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const { items, scanId, choose } = useSelectedReview(projectId);
  const rows = useEvidenceRows(projectId, scanId);
  const [params, setParams] = useSearchParams();
  const selected = params.get("evidence") ?? "";
  const detail = useEvidenceRow(projectId, scanId, selected);

  const loaded = rows.data?.pages.flatMap((p) => p.items) ?? [];
  // One review, one name: this line names the review with the same words the selector offers, so the screen never calls
  // the review being read two different things.
  const chosenIndex = items.findIndex((s) => s.scan_id === scanId);
  const chosenScan = items[chosenIndex];
  const reviewName = chosenScan ? reviewLabel(chosenScan, chosenIndex) : "";
  // Closing the panel returns focus to the row it was opened from, so a keyboard reader keeps their place.
  const rowRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const panelRef = useRef<HTMLHeadingElement>(null);
  const select = (id: string) => {
    const next = new URLSearchParams(params);
    if (id === "") next.delete("evidence");
    else next.set("evidence", id);
    setParams(next, { replace: true });
    // The panel opens above the list, so focus goes to it: otherwise a keyboard reader stays below what changed.
    if (id !== "") requestAnimationFrame(() => panelRef.current?.focus());
  };
  const closePanel = () => {
    const opened = selected;
    select("");
    requestAnimationFrame(() => rowRefs.current[opened]?.focus());
  };

  return (
    <section aria-labelledby="evidence-explorer-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Evidence</span>
      </nav>

      <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="evidence-explorer-h" className="text-2xl font-semibold tracking-tight">Evidence</h1>
          <p className="mt-1 text-xs text-fg-subtle">
            {scanId === "" ? "No review to read yet." : `${reviewName} · ${loaded.length} ${loaded.length === 1 ? "row" : "rows"} loaded`}
          </p>
        </div>
        {items.length > 0 && <ReviewSelector scans={items} value={scanId} onChange={choose} />}
      </div>

      <ProjectTabs projectId={projectId} />

      {items.length === 0 && (
        <div className="mt-6 rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
          <Fingerprint size={22} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">This project has no reviews yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">Evidence is stored with the review that produced it.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      {selected !== "" && (
        <section aria-labelledby="selected-evidence-h" className="mt-5 rounded-lg border border-border bg-surface p-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h2 id="selected-evidence-h" ref={panelRef} tabIndex={-1} className="text-sm font-semibold">Selected evidence</h2>
            <Button variant="ghost" size="sm" onClick={closePanel}>Close</Button>
          </div>
          {detail.isPending && <p role="status" className="mt-2 text-sm text-fg-muted">Loading evidence…</p>}
          {detail.error instanceof ApiError && detail.error.status === 404 && (
            <p role="alert" className="mt-2 text-sm text-fg-muted">This evidence row does not belong to this review.</p>
          )}
          {detail.isError && !(detail.error instanceof ApiError && detail.error.status === 404) && (
            <p role="alert" className="mt-2 text-sm text-danger">{describeError(detail.error)}</p>
          )}
          {detail.isSuccess && (
            <dl className="mt-3 space-y-2 text-xs">
              <div>
                <dt className="text-fg-subtle">Source</dt>
                <dd className="mt-0.5 font-mono text-fg-muted">{detail.data.source_kind}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Locator</dt>
                <dd className="mt-0.5 font-mono break-all text-fg-muted">{locatorText(detail.data.locator)}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Content digest</dt>
                <dd className="mt-0.5 font-mono break-all text-fg-muted">{detail.data.content_digest}</dd>
              </div>
              <div>
                <dt className="text-fg-subtle">Evidence id</dt>
                <dd className="mt-0.5 font-mono break-all text-fg-muted">{detail.data.id}</dd>
              </div>
            </dl>
          )}
        </section>
      )}

      {scanId !== "" && rows.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading evidence…</p>}

      {rows.isError && (
        <div role="alert" className="mt-4 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(rows.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void rows.refetch()}>Try again</Button>
        </div>
      )}

      {scanId !== "" && rows.isSuccess && loaded.length === 0 && (
        <p className="mt-4 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">This review stored no evidence rows.</p>
      )}

      {loaded.length > 0 && (
        <ul className="mt-4 divide-y divide-border rounded-lg border border-border bg-surface">
          {loaded.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <Badge tone="neutral">{e.source_kind}</Badge>
              <span className="min-w-0 flex-1 font-mono text-xs break-all text-fg-muted">{locatorText(e.locator)}</span>
              {/* One digest, one presentation: twelve characters and an ellipsis, the whole value on hover. */}
              <span className="font-mono text-[0.6875rem] text-fg-subtle" title={e.content_digest}>{e.content_digest.slice(0, 12)}…</span>
              {selected === e.id && <Badge tone="info">Selected</Badge>}
              <Button
                ref={(el) => {
                  rowRefs.current[e.id] = el;
                }}
                variant="outline"
                size="sm"
                onClick={() => select(e.id)}
                aria-label={`Open evidence ${e.id}`}
              >
                Open
              </Button>
            </li>
          ))}
        </ul>
      )}

      {rows.hasNextPage && (
        <Button
          variant="outline"
          size="sm"
          className="mt-4"
          disabled={rows.isFetchingNextPage}
          onClick={() => void rows.fetchNextPage()}
        >
          {rows.isFetchingNextPage ? "Loading…" : "Load more evidence"}
        </Button>
      )}
    </section>
  );
}
