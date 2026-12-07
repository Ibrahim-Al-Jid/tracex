// Owner 2, B3: the evidence explorer of one review (REQ-010). Every row is a locator and a content digest the review
// stored; opening one reads it back from its own route, so what is shown is what was stored, not a re-render of it.
import { ChevronRight, FileCode2, Fingerprint } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError } from "../api/client";
import { Button } from "../components/ui/button";
import { useToast } from "../components/ui/toast";
import { PageHeader } from "../components/ui/page-header";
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
  const { scans, items, scanId, choose } = useSelectedReview(projectId);
  const rows = useEvidenceRows(projectId, scanId);
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const selected = params.get("evidence") ?? "";
  const detail = useEvidenceRow(projectId, scanId, selected);
  const showingDetail = selected !== "" && scanId !== "";

  const loaded = rows.data?.pages.flatMap((p) => p.items) ?? [];
  // One review, one name: this line names the review with the same words the selector offers, so the screen never calls
  // the review being read two different things.
  const chosenIndex = items.findIndex((s) => s.scan_id === scanId);
  const chosenScan = items[chosenIndex];
  const reviewName = chosenScan ? reviewLabel(chosenScan, chosenIndex) : "";
  // Closing the panel returns focus to the row it was opened from, so a keyboard reader keeps their place.
  const rowRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const explorerRef = useRef<HTMLHeadingElement>(null);
  const panelRef = useRef<HTMLHeadingElement>(null);
  const focusAfterSelection = useRef<{ next: string; previous: string } | null>(null);

  useLayoutEffect(() => {
    const target = focusAfterSelection.current;
    if (target === null || target.next !== selected) return;
    focusAfterSelection.current = null;
    if (selected === "") (rowRefs.current[target.previous] ?? explorerRef.current)?.focus();
    else panelRef.current?.focus();
  }, [selected]);

  // The review keeps a location and a digest, never the source text, so the one thing a reader can take away from
  // this panel is the locator or the digest itself.
  async function copy(text: string, what: string) {
    try {
      await navigator.clipboard.writeText(text);
      toast.show({ message: `Copied the ${what}.` });
    } catch {
      toast.show({ message: `This browser would not let the page copy the ${what}. Select it and copy it by hand.` });
    }
  }

  const select = (id: string) => {
    if (id === selected) {
      panelRef.current?.focus();
      return;
    }
    focusAfterSelection.current = { next: id, previous: selected };
    const next = new URLSearchParams(params);
    if (id === "") next.delete("evidence");
    else next.set("evidence", id);
    setParams(next, { replace: true });
  };

  return (
    <section aria-labelledby="evidence-explorer-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Evidence</span>
      </nav>

      <PageHeader
        title="Evidence"
        titleId="evidence-explorer-h"
        titleRef={explorerRef}
        titleTabIndex={-1}
        meta={
          reviewName
            ? `${reviewName} · ${loaded.length} ${loaded.length === 1 ? "row" : "rows"} loaded`
            : "Inspect the locations and digests recorded by a review."
        }
        actions={items.length > 0 && <ReviewSelector scans={items} value={scanId} onChange={choose} />}
      />

      <ProjectTabs projectId={projectId} />

      {scans.isPending && scanId === "" && <p role="status" className="mt-5 text-sm text-fg-muted">Loading reviews…</p>}
      {scans.isError && scanId === "" && (
        <p role="alert" className="tx-panel mt-5 p-4 text-sm text-danger">{describeError(scans.error)}</p>
      )}
      {scans.isSuccess && items.length === 0 && scanId === "" && (
        <div className="mt-6 rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
          <Fingerprint size={20} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">This project has no reviews yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">Evidence is stored with the review that produced it.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      <div className="tx-evidence-grid" data-detail={showingDetail}>
        {showingDetail && (
          <section id="selected-evidence" aria-labelledby="selected-evidence-h" className="tx-panel tx-evidence-detail p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <h2 id="selected-evidence-h" ref={panelRef} tabIndex={-1} className="flex items-center gap-2 text-base font-semibold">
                <Fingerprint size={16} aria-hidden="true" className="text-accent" /> Selected evidence
              </h2>
              <Button variant="ghost" size="sm" onClick={() => select("")}>Close</Button>
            </div>
            {detail.isPending && <p role="status" className="mt-2 text-sm text-fg-muted">Loading evidence…</p>}
            {detail.error instanceof ApiError && detail.error.status === 404 && (
              <p role="alert" className="mt-2 text-sm text-fg-muted">This evidence row does not belong to this review.</p>
            )}
            {detail.isError && !(detail.error instanceof ApiError && detail.error.status === 404) && (
              <p role="alert" className="mt-2 text-sm text-danger">{describeError(detail.error)}</p>
            )}
            {detail.isSuccess && (
              <dl className="mt-3 space-y-3 rounded-lg bg-canvas p-4 text-xs">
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
            {detail.isSuccess && (
              <div className="mt-3">
                <div className="flex flex-wrap gap-2">
                  <Button variant="outline" size="sm" onClick={() => void copy(locatorText(detail.data.locator), "locator")}>
                    Copy locator
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => void copy(detail.data.content_digest, "digest")}>
                    Copy digest
                  </Button>
                </div>
                {/* Said once, plainly: there is no code pane because no route returns source lines, not because this
                    screen chose not to show them. */}
                <p className="mt-2 text-xs text-fg-subtle">
                  The review kept this location and a digest of what it read, not the source text, so there is no code to show here.
                </p>
              </div>
            )}
          </section>
        )}

        {scanId !== "" && (
          <div className="min-w-0">
            {rows.isPending && <p role="status" className="text-sm text-fg-muted">Loading evidence…</p>}

            {rows.isError && (
              <div role="alert" className="mt-4 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
                <p>{describeError(rows.error)}</p>
                <Button variant="outline" size="sm" className="mt-3" onClick={() => void rows.refetch()}>Try again</Button>
              </div>
            )}

            {rows.isSuccess && loaded.length === 0 && (
              <p className="tx-panel p-4 text-sm text-fg-muted">This review stored no evidence rows.</p>
            )}

            {loaded.length > 0 && (
              <ul aria-label="Evidence records" className="tx-panel p-1">
                {loaded.map((e) => (
                  <li key={e.id} className="tx-project-row flex flex-wrap items-center gap-3 rounded-lg px-3 py-3" data-selected={selected === e.id}>
                    <span aria-hidden="true" className="tx-icon-tile size-8"><FileCode2 size={16} /></span>
                    <div className="min-w-0 flex-1">
                      <p className="font-mono text-xs break-all text-fg">{locatorText(e.locator)}</p>
                      <p className="mt-1 text-xs text-fg-subtle">
                        <span>{e.source_kind}</span> · <span className="font-mono" title={e.content_digest}>{e.content_digest.slice(0, 12)}…</span>
                      </p>
                    </div>
                    <Button
                      ref={(el) => {
                        rowRefs.current[e.id] = el;
                      }}
                      variant="outline"
                      size="sm"
                      onClick={() => select(e.id)}
                      aria-label={`Open evidence ${e.id}`}
                      aria-expanded={selected === e.id}
                      aria-controls={selected === e.id ? "selected-evidence" : undefined}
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
          </div>
        )}
      </div>
    </section>
  );
}
