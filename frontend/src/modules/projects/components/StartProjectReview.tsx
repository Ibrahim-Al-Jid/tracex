import { PlayCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { Button } from "../../../shared/ui/forms/button";
import { Label } from "../../../shared/ui/forms/label";
import { LoadingBlock } from "../../../shared/ui/feedback/loading-block";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useAccount } from "../../account";
import { useCreateScan } from "../../assessments";
import { ModelConnectionPicker } from "../../assessments";
import type { useArtifacts } from "../../intake";
import type { Asset } from "../../intake";
import { ModelCatalogue } from "../../models";
import { useCodeSharing } from "../../settings";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

const selectClass =
  "tx-native-select block h-9 w-full px-2 text-sm focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50";

/** The words the ranking context uses when the owner has not said: unknown is an answer, not a blank. */
const contextWord = (value: string | undefined) => {
  const word = value ?? "unknown";
  return word === "unknown" ? "Unknown" : word.charAt(0).toUpperCase() + word.slice(1);
};

export function StartProjectReview({ projectId, artifacts, assets, sources }: {
  projectId: string;
  artifacts: ReturnType<typeof useArtifacts>;
  assets: readonly Asset[];
  sources: ReadonlyMap<string, string>;
}) {
  const navigate = useNavigate();
  const { hash } = useLocation();
  const startScan = useCreateScan(projectId);
  const sharing = useCodeSharing();
  const [chosenAssetId, setChosenAssetId] = useState<string | null>(null);
  // Which connection the next scan may use; null keeps it the deterministic-only scan (ADR-037).
  const account = useAccount();
  const [modelChoice, setModelChoice] = useState<{ connection_id: string; model_id: string | null } | null>();
  const choice = modelChoice === undefined ? account.data?.default_model : modelChoice;
  const modelConnectionId = choice?.connection_id ?? null;
  const modelId = choice?.model_id ?? null;
  // The empty state's action is a router link, so the fragment arrives as router state and not as a browser jump: the
  // heading it names is brought into view and takes focus, which keeps a keyboard reader in the same place a mouse
  // reader lands.
  useEffect(() => {
    if (hash !== "#start-h") return;
    const heading = document.getElementById("start-h");
    if (heading === null) return;
    heading.scrollIntoView({ block: "start" });
    heading.focus();
  }, [hash]);

  const sourceId = chosenAssetId !== null && sources.has(chosenAssetId) ? chosenAssetId : (sources.keys().next().value ?? null);
  const assetsById = new Map(assets.map((asset) => [asset.id, asset]));
  const declared = sourceId !== null ? assetsById.get(sourceId) : undefined;
  // One sentence for what this review will do, true for the state it is in. With no connection picked there is no seam,
  // so the review is the deterministic-only scan whatever the sharing setting says. With one picked, the account's
  // sharing setting decides whether source files go into the requests, not whether the requests happen: the flag
  // excludes files (scope.py) and the model call still dispatches with findings and metadata (analysis.py).
  const modelLine =
    modelConnectionId === null
      ? "Deterministic checks only: no model connection is picked."
      : sharing.isPending
        ? "Reading this account's code sharing setting…"
        : sharing.isError
          ? "This account's code sharing setting could not be read, so this page cannot say whether your source files are sent."
          : sharing.data.share_code_with_models
            ? "Deterministic checks, then model analysis on the connection you picked, with the source it reads."
            : "Code sharing is off: model analysis runs on findings and metadata, and your source files are never sent.";
  const rankingLine = `Ranking context: exposure ${contextWord(declared?.exposure)}, criticality ${contextWord(declared?.criticality)}.`;
  return (
    <section aria-labelledby="start-h" className="tx-panel">
      <div className="border-b border-border px-5 py-4">
        <h2 id="start-h" tabIndex={-1} className="flex items-center gap-2 text-base font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
          <PlayCircle size={16} aria-hidden="true" className="text-fg-subtle" /> Start a review
        </h2>
        <p className="mt-1 text-xs text-fg-muted">The latest upload of the source you pick.</p>
      </div>

      <div className="px-5 py-4">
        <h3 className="text-sm font-semibold">Review settings</h3>

        {artifacts.isPending && <LoadingBlock label="Loading the uploads…" rows={2} className="py-3" />}
        {artifacts.isError && <ErrorNotice className="py-3 text-sm" message={describeDisplayError(artifacts.error)} />}
        {artifacts.isSuccess && sources.size === 0 && (
          <p className="pt-3 text-sm text-fg-muted">
            Nothing uploaded yet. <Link className="text-accent underline" to={`/projects/${projectId}/intake/source`}>Add input</Link>
          </p>
        )}

        {artifacts.isSuccess && (
          <div className="mt-3 space-y-3">
            {sourceId !== null && (
              <div className="max-w-md">
                <Label htmlFor="start-snapshot">Source</Label>
                <select
                  id="start-snapshot"
                  className={selectClass}
                  value={sourceId}
                  onChange={(e) => setChosenAssetId(e.target.value)}
                  disabled={startScan.isPending}
                >
                  {[...sources].map(([id, digest]) => (
                    <option key={id} value={id}>
                      {assetsById.get(id)?.identifier ?? `Source ${digest.slice(0, 16)}…`}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* The connection belongs to the panel whether or not there is anything to review yet: it is a setting of
                the next review, so a project with no snapshot still shows what that review would use. */}
            <ModelConnectionPicker
              value={modelConnectionId}
              onChange={(id) => setModelChoice(id === null ? null : {
                connection_id: id,
                // The account default is the only stored choice there is. A per-connection model preference used to
                // be read from localStorage here, and nothing in the app ever wrote it, so the read could only return
                // a value left behind by an older build. The picker shows the catalogue and the owner chooses.
                model_id: account.data?.default_model?.connection_id === id ? account.data.default_model.model_id : null,
              })}
              disabled={startScan.isPending || sourceId === null}
            />
            {modelConnectionId !== null && (
              <ModelCatalogue key={modelConnectionId} connectionId={modelConnectionId}
                selection={{ value: modelId, onChange: (id) => setModelChoice({ connection_id: modelConnectionId, model_id: id }) }} disabled={startScan.isPending} />
            )}

            {/* What this review will do, said once, so nothing about it is a surprise after it starts. */}
            <ul className="space-y-1 rounded-lg bg-surface-raised p-3 text-xs text-fg-muted">
              <li>{modelLine}</li>
              <li>{rankingLine}</li>
            </ul>

            {sourceId !== null && (
              <div>
                <Button
                  variant="strong"
                  disabled={startScan.isPending || (modelChoice === undefined && account.isPending)
                    || (modelConnectionId !== null && modelId === null)}
                  onClick={() => {
                    startScan.mutate(
                      { asset_id: sourceId, model_connection_id: modelConnectionId, ...(modelId === null ? {} : { model_id: modelId }) },
                      { onSuccess: (r) => navigate(`/projects/${projectId}/scans/${r.scan_id}`) },
                    );
                  }}
                >
                  <PlayCircle size={14} aria-hidden="true" /> {startScan.isPending ? "Starting…" : "Start review"}
                </Button>
              </div>
            )}
            {startScan.isError && <ErrorNotice className="text-xs" message={describeDisplayError(startScan.error)} />}
          </div>
        )}
      </div>
    </section>
  );
}
