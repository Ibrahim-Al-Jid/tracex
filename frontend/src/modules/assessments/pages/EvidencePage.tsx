import "../evidence/evidence.css";
// Owner 2, B3: the evidence explorer of one review (REQ-010). Every row is a locator and a content digest the review
// stored; opening one reads it back from its own route, so what is shown is what was stored, not a re-render of it.
import { ChevronRight, Fingerprint } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { useToast } from "../../../shared/ui/feedback/toast";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { ReviewSelector, reviewLabel, useSelectedReview } from "../history/ReviewSelector";
import { useEvidenceRow, useEvidenceRows } from "../evidence/hooks";
import { EvidenceDetails } from "../evidence/EvidenceDetails";
import { EvidenceRecords } from "../evidence/EvidenceRecords";
import { useProject } from "../../projects/hooks";
import { describeError } from "../../../shared/utilities/errors";
import { ProjectTabs } from "../../projects/ProjectTabs";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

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
  const loaded = rows.data?.pages.flatMap((page) => page.items) ?? [];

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
        <Link to="/home" className="inline-flex min-h-6 items-center hover:text-fg-muted">Home</Link>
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
        <ErrorNotice className="tx-panel mt-5 p-4 text-sm" message={describeError(scans.error)} />
      )}
      {scans.isSuccess && items.length === 0 && scanId === "" && (
        <EmptyState
          icon={<Fingerprint size={20} />}
          title="This project has no reviews yet"
          line="Evidence is stored with the review that produced it."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
            </Button>
          }
        />
      )}

      <div className="tx-evidence-grid" data-detail={showingDetail}>
        {showingDetail && <EvidenceDetails detail={detail} panelRef={panelRef} onClose={() => select("")} copy={copy} />}
        {scanId !== "" && (
          <EvidenceRecords rows={rows} selected={selected} select={select} registerRow={(id, element) => {
            rowRefs.current[id] = element;
          }} />
        )}
      </div>
    </section>
  );
}
