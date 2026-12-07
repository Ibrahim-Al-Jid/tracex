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

/** Embedded, the declarations drop their panel and their own heading: the disclosure they sit in already says both. */
export function AssetDeclarations({ projectId, embedded = false }: { projectId: string; embedded?: boolean }) {
  const assets = useAssets(projectId);
  const declare = useDeclareAsset(projectId);
  const items = assets.data?.items ?? [];

  return (
    <section aria-labelledby="assets-h" className={embedded ? "" : "tx-panel"}>
      {embedded ? (
        <p className="px-4 pt-3 text-xs text-fg-muted">
          How an asset is reached and how much it matters both weigh on how its findings are ranked. Leaving either
          unknown is allowed; the review then ranks without that weight.
        </p>
      ) : (
        <div className="border-b border-border px-4 py-3">
          <h2 id="assets-h" className="text-sm font-semibold">Asset exposure and criticality</h2>
          <p className="mt-1 text-xs text-fg-muted">
            How an asset is reached and how much it matters both weigh on how its findings are ranked. Leaving either
            unknown is allowed; the review then ranks without that weight.
          </p>
        </div>
      )}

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
                <span className="mt-0.5 block font-mono text-xs text-fg-subtle">{asset.kind}</span>
              </span>
              <div className="text-xs text-fg-subtle">
                <label htmlFor={`asset-${asset.id}-exposure`} className="mb-1 block">Exposure</label>
                <select
                  id={`asset-${asset.id}-exposure`}
                  className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                  value={asset.exposure}
                  disabled={declare.isPending}
                  onChange={(e) => declare.mutate({ assetId: asset.id, body: { exposure: e.target.value as "unknown" | "internal" | "internet" } })}
                >
                  {EXPOSURE.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div className="text-xs text-fg-subtle">
                <label htmlFor={`asset-${asset.id}-criticality`} className="mb-1 block">Criticality</label>
                <select
                  id={`asset-${asset.id}-criticality`}
                  className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                  value={asset.criticality}
                  disabled={declare.isPending}
                  onChange={(e) => declare.mutate({ assetId: asset.id, body: { criticality: e.target.value as "unknown" | "low" | "medium" | "high" | "critical" } })}
                >
                  {CRITICALITY.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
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
