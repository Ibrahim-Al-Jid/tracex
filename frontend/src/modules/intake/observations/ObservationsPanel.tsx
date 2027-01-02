// Owner 3, 3-F06: observations entered from the interface, and the list of what has been recorded. An observation is
// stored as data and nothing reads it for meaning, so the screen says what it is rather than implying an interpretation.
import { ClipboardList } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useAssets } from "../assets/hooks";
import { useImportObservations, useObservations } from "./hooks";

/**
 * The captured instant, as one Date rendered once in the reader's own zone.
 *
 * The served string carries the server's offset, so reformatting it twice would let the day come from one calendar and
 * the clock from another: a capture at 23:30 with a positive offset would show the reader's local day beside the
 * server's clock, which is a wrong instant shown as if it were right. Both halves are therefore formatted from the same
 * parsed Date, in the same zone, and the date helper is not used here for that reason - it formats a day and nothing
 * else, and this row needs the day and the clock to agree.
 */
export function capturedAt(iso: string, timeZone?: string): string {
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "unknown time";
  // `timeZone` is the reader's own zone in the product; a test passes one so the rollover it claims to cover really
  // happens on every runner rather than only on a runner that happens to sit west of the offset in the example.
  const day = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone })
    .format(at);
  const clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZoneName: "short", timeZone })
    .format(at);
  return `${day} ${clock}`;
}

export function ObservationsPanel({ projectId }: { projectId: string }) {
  const assets = useAssets(projectId);
  const [assetId, setAssetId] = useState<string>("");
  const observations = useObservations(projectId, assetId);
  const importRecords = useImportObservations(projectId, assetId);
  const [source, setSource] = useState("");
  const [capturedAtValue, setCapturedAtValue] = useState("");
  const [environment, setEnvironment] = useState("production");
  const [content, setContent] = useState("");
  const [contentProblem, setContentProblem] = useState<string | null>(null);
  const rows = observations.data?.pages.flatMap((page) => page.items) ?? [];
  const ready = source.trim().length > 0 && capturedAtValue.length > 0 && environment.trim().length > 0;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || assetId === "") return;
    let parsed: unknown;
    try {
      parsed = content.trim() === "" ? {} : JSON.parse(content);
    } catch {
      setContentProblem("The content has to be JSON: the record is stored as data, and a document that is not JSON is not data.");
      return;
    }
    setContentProblem(null);
    importRecords.mutate(
      [{ source: source.trim(), captured_at: new Date(capturedAtValue).toISOString(),
         environment: environment.trim(), content: parsed }],
      { onSuccess: () => { setSource(""); setCapturedAtValue(""); setContent(""); } },
    );
  }

  return (
    <section aria-labelledby="observations-h" className="tx-panel">
      <div className="border-b border-border px-4 py-3">
        <h2 id="observations-h" className="text-sm font-semibold">Observations</h2>
        <p className="mt-1 text-xs text-fg-muted">
          What another system observed, entered as records against an asset. Each record is stored as data: nothing here
          reads it for meaning, and nothing executes it.
        </p>
      </div>

      <div className="grid gap-3 px-4 py-3">
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>The asset these observations are about</span>
          <select
            className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
            value={assetId}
            onChange={(e) => setAssetId(e.target.value)}
          >
            <option value="">Choose an asset</option>
            {(assets.data?.items ?? []).map((asset) => (
              <option key={asset.id} value={asset.id}>{asset.identifier} ({asset.kind})</option>
            ))}
          </select>
        </label>
        {assets.isError && <ErrorNotice className="text-xs" message={describeDisplayError(assets.error)} />}
        {assets.isSuccess && (assets.data?.items ?? []).length === 0 && (
          <p className="text-xs text-fg-subtle">This project has no assets yet, so there is nothing to record against.</p>
        )}
      </div>

      <form className="grid gap-3 border-t border-border px-4 py-3" onSubmit={submit}>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>Where it came from</span>
          <input className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
                 value={source} onChange={(e) => setSource(e.target.value)} />
        </label>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>When the source captured it</span>
          <input type="datetime-local" className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
                 value={capturedAtValue} onChange={(e) => setCapturedAtValue(e.target.value)} />
        </label>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>Environment</span>
          <input className="min-h-6 rounded-md border border-border bg-surface px-2 py-1 text-xs text-fg"
                 value={environment} onChange={(e) => setEnvironment(e.target.value)} />
        </label>
        <label className="grid gap-1 text-xs text-fg-subtle">
          <span>The record itself, as JSON</span>
          <textarea rows={4} className="rounded-md border border-border bg-surface px-2 py-1 font-mono text-xs text-fg"
                    value={content} onChange={(e) => setContent(e.target.value)} />
        </label>
        {contentProblem && <p className="text-xs text-danger">{contentProblem}</p>}
        <div className="flex items-center gap-2">
          <Button type="submit" size="sm" disabled={!ready || assetId === "" || importRecords.isPending}>
            Record it
          </Button>
          {assetId === "" && <span className="text-xs text-fg-subtle">Choose an asset first.</span>}
        </div>
        {importRecords.isError && <ErrorNotice className="text-xs" message={describeDisplayError(importRecords.error)} />}
      </form>

      {assetId !== "" && observations.isPending && (
        <p role="status" className="border-t border-border px-4 py-3 text-sm text-fg-muted">Loading observations…</p>
      )}
      {assetId !== "" && observations.isError && (
        <ErrorNotice className="border-t border-border px-4 py-3 text-sm" message={describeDisplayError(observations.error)} />
      )}
      {assetId !== "" && observations.isSuccess && rows.length === 0 && (
        <EmptyState icon={<ClipboardList size={20} />} title="Nothing recorded yet"
                    line="Record one above: where it came from, when, and the record itself." />
      )}

      {rows.length > 0 && (
        <ul className="divide-y divide-border border-t border-border">
          {rows.map((row) => (
            <li key={row.id} className="grid gap-1 px-4 py-3 text-xs">
              <span className="flex flex-wrap items-center gap-2">
                <span className="text-fg">{row.source}</span>
                <span className="text-fg-subtle">{row.environment}</span>
                <span className="text-fg-subtle">{row.record_count} record(s)</span>
              </span>
              <span className="text-fg-subtle">captured {capturedAt(row.captured_at)}</span>
            </li>
          ))}
        </ul>
      )}
      {observations.hasNextPage && (
        <div className="px-4 py-3">
          <Button type="button" size="sm" disabled={observations.isFetchingNextPage}
                  onClick={() => void observations.fetchNextPage()}>
            {observations.isFetchingNextPage ? "Loading…" : "Load more observations"}
          </Button>
        </div>
      )}
    </section>
  );
}
