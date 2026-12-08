import { formatDate } from "../../../shared/utilities/date";
import type { Artifact } from "../../intake/archive/api";
import type { Asset } from "../../intake/assets/api";

export function latestSources(artifacts: readonly Artifact[]) {
  const sources = new Map<string, string>();
  for (const artifact of artifacts) {
    if (!sources.has(artifact.asset_id)) sources.set(artifact.asset_id, artifact.digest);
  }
  return sources;
}

export function ProjectSourceSummary({ sources, artifacts, assets }: {
  sources: ReadonlyMap<string, string>;
  artifacts: readonly Artifact[];
  assets: readonly Asset[];
}) {
  const newestUpload = artifacts.reduce<string | null>((newest, artifact) => (newest === null || artifact.created_at > newest ? artifact.created_at : newest), null);
  const latestUpload = newestUpload === null ? "None yet" : formatDate(newestUpload);
  const declaredCount = assets.filter((asset) => sources.has(asset.id) && (asset.exposure !== "unknown" || asset.criticality !== "unknown")).length;
  return (
    <section aria-labelledby="glance-h" className="tx-panel mt-4">
      <h2 id="glance-h" className="border-b border-border px-4 py-3 text-sm font-semibold">At a glance</h2>
      <dl className="divide-y divide-border text-sm">
        <div className="flex items-baseline justify-between gap-3 px-4 py-2">
          <dt className="text-fg-muted">Sources</dt>
          <dd className="text-fg">{sources.size === 0 ? "None yet" : `${sources.size} uploaded`}</dd>
        </div>
        <div className="flex items-baseline justify-between gap-3 px-4 py-2">
          <dt className="text-fg-muted">Latest upload</dt>
          <dd className="text-fg">{latestUpload}</dd>
        </div>
        {sources.size > 0 && (
          <div className="flex items-baseline justify-between gap-3 px-4 py-2">
            <dt className="text-fg-muted">Declared</dt>
            <dd className="text-fg">{declaredCount} of {sources.size}</dd>
          </div>
        )}
      </dl>
    </section>
  );
}
