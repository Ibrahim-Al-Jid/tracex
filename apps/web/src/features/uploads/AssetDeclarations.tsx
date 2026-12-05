// Owner 2, M5: the owner says how each asset is reached and how important it is (ADR-036). Both answers feed the
// scoring of every finding on that asset, so the screen says what the choice does rather than only storing it.
import { Button } from "../../components/ui/button";
import { describeError } from "../../lib/errors";
import { useAssets, useDeclareAsset } from "./hooks";

const EXPOSURE = [
  { value: "unknown", label: "Unknown" },
  { value: "internal", label: "Internal only" },
  { value: "internet", label: "Reachable from the internet" },
];
const CRITICALITY = [
  { value: "unknown", label: "Unknown" },
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
  { value: "critical", label: "Critical" },
];

export function AssetDeclarations({ projectId }: { projectId: string }) {
  const assets = useAssets(projectId);
  const declare = useDeclareAsset(projectId);
  const items = assets.data?.items ?? [];

  return (
    <section aria-labelledby="assets-h" className="rounded-lg border border-border bg-surface">
      <div className="border-b border-border px-4 py-3">
        <h2 id="assets-h" className="text-sm font-semibold">Asset exposure and criticality</h2>
        <p className="mt-1 text-xs text-fg-muted">
          How an asset is reached and how much it matters both weigh on how its findings are ranked. Leaving either
          unknown is allowed; the review then ranks without that weight.
        </p>
      </div>

      {assets.isPending && <p role="status" className="px-4 py-3 text-sm text-fg-muted">Loading assets…</p>}
      {assets.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(assets.error)}</p>}
      {assets.isSuccess && items.length === 0 && (
        <p className="px-4 py-4 text-sm text-fg-muted">No assets yet. Upload an archive or import a repository first.</p>
      )}

      {items.length > 0 && (
        <ul className="divide-y divide-border">
          {items.map((asset) => (
            <li key={asset.id} className="flex flex-wrap items-end gap-3 px-4 py-3">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm text-fg">{asset.identifier}</span>
                <span className="mt-0.5 block font-mono text-[0.6875rem] text-fg-subtle">{asset.kind}</span>
              </span>
              <label className="text-xs text-fg-subtle">
                <span className="mb-1 block">Exposure</span>
                <select
                  className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                  value={asset.exposure}
                  disabled={declare.isPending}
                  onChange={(e) => declare.mutate({ assetId: asset.id, body: { exposure: e.target.value as "unknown" | "internal" | "internet" } })}
                  aria-label={`Exposure of ${asset.identifier}`}
                >
                  {EXPOSURE.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </label>
              <label className="text-xs text-fg-subtle">
                <span className="mb-1 block">Criticality</span>
                <select
                  className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                  value={asset.criticality}
                  disabled={declare.isPending}
                  onChange={(e) => declare.mutate({ assetId: asset.id, body: { criticality: e.target.value as "unknown" | "low" | "medium" | "high" | "critical" } })}
                  aria-label={`Criticality of ${asset.identifier}`}
                >
                  {CRITICALITY.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </label>
            </li>
          ))}
        </ul>
      )}

      {declare.isError && (
        <div role="alert" className="border-t border-border px-4 py-3 text-sm text-danger">
          <p>{describeError(declare.error)}</p>
          <Button variant="outline" size="sm" className="mt-2" onClick={() => void assets.refetch()}>Read the saved values again</Button>
        </div>
      )}
    </section>
  );
}
