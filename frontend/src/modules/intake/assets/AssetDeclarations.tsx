// Owner 2, M5: the owner says how each asset is reached and how important it is (ADR-036). Both answers feed the
// scoring of every finding on that asset, so the screen says what the choice does rather than only storing it.
import { FileJson, Package } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { EmptyState } from "../../../shared/ui/feedback/empty-state";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useAssets, useDeclareAsset } from "./hooks";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

type Field = "exposure" | "criticality";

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
  // What the reader chose, per asset and per field, until the answer arrives. A select bound to the saved value alone
  // showed the old answer for the whole round trip, which reads as the choice having been ignored.
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState<Record<string, string>>({});
  const key = (assetId: string, field: Field) => `${assetId}:${field}`;
  const shown = (asset: (typeof items)[number], field: Field) => chosen[key(asset.id, field)] ?? asset[field];

  function save(asset: (typeof items)[number], field: Field, value: string) {
    const k = key(asset.id, field);
    setChosen((c) => ({ ...c, [k]: value }));
    setFailed((f) => {
      const next = { ...f };
      delete next[k];
      return next;
    });
    declare.mutate(
      { assetId: asset.id, body: { [field]: value } as Parameters<typeof declare.mutate>[0]["body"] },
      {
        // A refused write puts the saved value back and says so on that row, rather than leaving the reader looking at
        // a choice the server never took.
        onError: (error) => {
          setChosen((c) => {
            const next = { ...c };
            delete next[k];
            return next;
          });
          setFailed((f) => ({ ...f, [k]: describeDisplayError(error) }));
        },
      },
    );
  }

  return (
    <section aria-labelledby="assets-h" className={embedded ? "" : "tx-panel"}>
      {embedded ? (
        <p className="px-4 pt-3 text-xs text-fg-muted">
          Exposure and criticality both weigh on how findings here are ranked, and either can stay unknown.
        </p>
      ) : (
        <div className="border-b border-border px-4 py-3">
          <h2 id="assets-h" className="text-sm font-semibold">Asset exposure and criticality</h2>
          <p className="mt-1 text-xs text-fg-muted">
            Exposure and criticality both weigh on how findings on this asset are ranked. Either can stay unknown, and
            the review then ranks without it.
          </p>
        </div>
      )}

      {assets.isPending && <p role="status" className="px-4 py-3 text-sm text-fg-muted">Loading assets…</p>}
      {assets.isError && <ErrorNotice className="px-4 py-3 text-sm" message={describeDisplayError(assets.error)} />}
      {assets.isSuccess && items.length === 0 && (
        <EmptyState
          icon={<Package size={20} />}
          title="No assets yet"
          line="Upload a ZIP or import a repository from Input to declare its exposure and criticality here."
          action={
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/intake/source`}>Go to Input</Link>
            </Button>
          }
        />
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
                  value={shown(asset, "exposure")}
                  onChange={(e) => save(asset, "exposure", e.target.value)}
                >
                  {EXPOSURE.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              <div className="text-xs text-fg-subtle">
                <label htmlFor={`asset-${asset.id}-criticality`} className="mb-1 block">Criticality</label>
                <select
                  id={`asset-${asset.id}-criticality`}
                  className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                  value={shown(asset, "criticality")}
                  onChange={(e) => save(asset, "criticality", e.target.value)}
                >
                  {CRITICALITY.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </div>
              {/* Only an openapi asset holds a contract, so only that row offers the way to it: the contract screen is
                  per asset, and a link from a row that cannot have one would be a link to a screen that refuses it. */}
              {asset.kind === "openapi" && (
                <Button variant="outline" size="sm" asChild>
                  <Link to={`/projects/${projectId}/assets/${asset.id}/contract`}>
                    <FileJson size={14} aria-hidden="true" /> OpenAPI contract
                  </Link>
                </Button>
              )}
              {(["exposure", "criticality"] as Field[]).map((field) =>
                failed[key(asset.id, field)] === undefined ? null : (
                  <ErrorNotice key={field} className="w-full text-xs" message={String(failed[key(asset.id, field)])} />
                ),
              )}
            </li>
          ))}
        </ul>
      )}

      {Object.keys(failed).length > 0 && (
        <div className="border-t border-border px-4 py-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setFailed({});
              void assets.refetch();
            }}
          >
            Read the saved values again
          </Button>
        </div>
      )}
    </section>
  );
}
