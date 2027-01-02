import { FileCode2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Select } from "../../../shared/ui/forms/select";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { describeDisplayError } from "../../../shared/utilities/errors";
import type { useEvidenceRows } from "./hooks";
import { locatorText } from "./locator";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

export function EvidenceRecords({ rows, selected, registerRow, select }: {
  rows: ReturnType<typeof useEvidenceRows>;
  selected: string;
  registerRow: (id: string, element: HTMLButtonElement | null) => void;
  select: (id: string) => void;
}) {
  const loaded = rows.data?.pages.flatMap((page) => page.items) ?? [];
  // The evidence route takes no filter (the contract carries `limit` and `cursor` only), so the filter is over what the
  // pages already hold. That is honest for a review of this size and is the reason the count says "loaded".
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const kinds = useMemo(() => Array.from(new Set(loaded.map((row) => row.source_kind))).sort(), [loaded]);
  const needle = query.trim().toLowerCase();
  const shown = loaded.filter((row) =>
    (kind === "" || row.source_kind === kind) && (needle === "" || locatorText(row.locator).toLowerCase().includes(needle)));
  return (
    <div className="min-w-0">
      {loaded.length > 0 && (
        <div className="mb-3 flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1 basis-48">
            <label htmlFor="evidence-search" className="mb-1 block text-xs text-fg-muted">Search a locator</label>
            <Input id="evidence-search" type="search" value={query} placeholder="path/to/file.py"
              onChange={(event) => setQuery(event.target.value)} className="h-9" />
          </div>
          <div>
            <label htmlFor="evidence-kind" className="mb-1 block text-xs text-fg-muted">Source</label>
            <Select id="evidence-kind" value={kind} onChange={(event) => setKind(event.target.value)} className="w-44">
              <option value="">Any source ({loaded.length} loaded)</option>
              {kinds.map((value) => <option key={value} value={value}>{value}</option>)}
            </Select>
          </div>
        </div>
      )}
      {rows.isPending && <LoadingBlock label="Loading the evidence…" rows={5} />}

      {rows.isError && (
        <ErrorNotice variant="banner" className="mt-4" message={describeDisplayError(rows.error)} onRetry={() => void rows.refetch()} />
      )}

      {rows.isSuccess && loaded.length === 0 && (
        <p className="tx-panel p-4 text-sm text-fg-muted">This review stored no evidence rows.</p>
      )}

      {loaded.length > 0 && shown.length === 0 && (
        <p role="status" className="tx-panel p-4 text-sm text-fg-muted">
          No evidence in the {loaded.length} loaded {loaded.length === 1 ? "row" : "rows"} matches that. Load more, or clear
          the search.
        </p>
      )}

      {shown.length > 0 && (
        <ul aria-label="Evidence records" className="tx-panel p-1">
          {shown.map((e) => (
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
