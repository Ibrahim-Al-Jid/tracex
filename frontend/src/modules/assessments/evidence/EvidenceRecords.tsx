import { FileCode2 } from "lucide-react";
import { Button } from "../../../shared/ui/forms/button";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { describeError } from "../../../shared/utilities/errors";
import type { useEvidenceRows } from "./hooks";
import { locatorText } from "./locator";

export function EvidenceRecords({ rows, selected, registerRow, select }: {
  rows: ReturnType<typeof useEvidenceRows>;
  selected: string;
  registerRow: (id: string, element: HTMLButtonElement | null) => void;
  select: (id: string) => void;
}) {
  const loaded = rows.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <div className="min-w-0">
      {rows.isPending && <LoadingBlock label="Loading the evidence…" rows={5} />}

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
                ref={(element) => registerRow(e.id, element)}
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
  );
}
