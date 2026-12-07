// Owner 2, B2: project workspace - upload, artifacts, scans (TRX-03, TRX-05).
import { ChevronRight, FolderGit2, Pencil, PlayCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { useProject } from "../features/projects/hooks";
import { ModelConnectionPicker } from "../features/scans/ModelConnectionPicker";
import { useCreateScan, useScans } from "../features/scans/hooks";
import { useArtifacts, useAssets } from "../features/uploads/hooks";
import { useCodeSharing } from "../features/account/hooks";
import { Label } from "../components/ui/label";
import { PageHeader } from "../components/ui/page-header";
import { AssetDeclarations } from "../features/uploads/AssetDeclarations";
import { UploadPanel } from "../features/uploads/UploadPanel";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { LoadingBlock } from "../components/ui/loading-block";
import { EmptyState } from "../components/ui/empty-state";
import { Workspace } from "../layouts/Workspace";
import { ProjectLifecycle } from "../features/projects/ProjectLifecycle";
import { refusalFor, restoreWindowFor } from "../features/projects/restore-window";

const selectClass =
  "block h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50";

/** The words the ranking context uses when the owner has not said: unknown is an answer, not a blank. */
const contextWord = (value: string | undefined) => {
  const word = value ?? "unknown";
  return word === "unknown" ? "Unknown" : word.charAt(0).toUpperCase() + word.slice(1);
};

export function ProjectOverviewPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const { hash } = useLocation();
  const project = useProject(projectId);
  const artifacts = useArtifacts(projectId);
  const scans = useScans(projectId);
  const startScan = useCreateScan(projectId);
  const assets = useAssets(projectId);
  const sharing = useCodeSharing();
  const [chosenAssetId, setChosenAssetId] = useState<string | null>(null);
  // Which connection the next scan may use; null keeps it the deterministic-only scan (ADR-037).
  const [modelConnectionId, setModelConnectionId] = useState<string | null>(null);
  // A deleted project stops being readable, so the restore window is what the delete noted, not something this page can
  // read back: the 404 below is what says the project is in its window.
  const deletion = restoreWindowFor(projectId);
  // A restore that was refused has no window left to read, but the refusal is what this screen has to say, so it keeps
  // the reader here instead of dropping them on the 404 below.
  const refusal = refusalFor(projectId);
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

  if (project.isPending) return <LoadingBlock label="Loading the project…" rows={3} className="mt-4" />;
  // Only a delete made in this tab opens this screen: a project that was never readable is not one being deleted.
  if (project.error instanceof ApiError && project.error.status === 404 && (deletion !== null || refusal !== null)) {
    const name = deletion === null || deletion.name === "" ? "This project" : deletion.name;
    return (
      <section aria-labelledby="overview-h">
        <h1 id="overview-h" className="text-2xl font-semibold tracking-tight">{name}</h1>
        <p className="mt-1 text-xs text-fg-subtle">Nothing under it is readable while it is deleted. Restoring it, while the window is open, brings it all back.</p>
        <div className="mt-6">
          <ProjectLifecycle projectId={projectId} state="deleting" name={name} refusal={refusal} />
        </div>
      </section>
    );
  }
  if (project.error instanceof ApiError && project.error.status === 404) {
    return <p role="alert">This project does not exist or you do not have access.</p>;
  }
  if (project.isError) return <p role="alert">{describeError(project.error)}</p>;

  const p = project.data;
  const latest = scans.data?.items[0] ?? null;
  const live = latest !== null && (latest.state === "running" || latest.state === "queued");
  const sources = new Map<string, string>();
  for (const artifact of artifacts.data?.items ?? []) {
    if (!sources.has(artifact.asset_id)) sources.set(artifact.asset_id, artifact.digest);
  }
  const sourceId = chosenAssetId !== null && sources.has(chosenAssetId) ? chosenAssetId : (sources.keys().next().value ?? null);
  const assetsById = new Map((assets.data?.items ?? []).map((asset) => [asset.id, asset]));
  // The facts a reader wants before the panel below explains how to start one: how much source is here, when it last
  // arrived, and how much of it has been declared. Nothing here is said twice anywhere else on the screen.
  const uploads = artifacts.data?.items ?? [];
  const newestUpload = uploads.reduce<string | null>((newest, artifact) => (newest === null || artifact.created_at > newest ? artifact.created_at : newest), null);
  const latestUpload = newestUpload === null ? "None yet" : formatDate(newestUpload);
  const declaredCount = (assets.data?.items ?? []).filter((asset) => sources.has(asset.id) && (asset.exposure !== "unknown" || asset.criticality !== "unknown")).length;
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
    <section aria-labelledby="overview-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={14} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">{p.name}</span>
      </nav>

      <PageHeader
        title={p.name}
        titleId="overview-h"
        meta={
          <>
            {/* An active project is the normal case, so it says nothing; a project on its way out has to say so. */}
            {p.state !== "active" && <Badge tone="warn">{p.state}</Badge>}
            <span>Created {formatDate(p.created_at)}</span>
          </>
        }
        actions={
          <>
            {/* Changing the project is not part of the work, so it lives on the project's own settings screen. */}
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/settings`}>
                <Pencil size={14} aria-hidden="true" /> Project settings
              </Link>
            </Button>
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/intake`}>
                <FolderGit2 size={14} aria-hidden="true" /> Import from GitHub
              </Link>
            </Button>
          </>
        }
      />

      <ProjectTabs projectId={projectId} />

      <Workspace rail={
        <>
        <section aria-labelledby="reviews-h" className="tx-panel">
          <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
            <h2 id="reviews-h" className="text-sm font-semibold">Latest review</h2>
            {/* The one fact worth having before the reader scrolls: the accent means still moving, a green dot means done. */}
            {latest !== null && (
              <span className={live
                ? "inline-flex items-center gap-1.5 rounded-full bg-accent px-2 py-0.5 text-xs font-semibold text-accent-fg"
                : "inline-flex items-center gap-1.5 rounded-full bg-surface-raised px-2 py-0.5 text-xs font-medium text-fg-muted"}>
                <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${live ? "bg-accent-fg" : "bg-ok"}`} />
                {latest.state === "running" ? "Running" : latest.state === "queued" ? "Queued" : latest.state === "failed" ? "Failed" : "Finished"}
              </span>
            )}
          </div>
          {scans.isPending && <LoadingBlock label="Loading the reviews…" rows={2} className="px-4 py-3" />}
          {scans.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(scans.error)}</p>}
          {scans.isSuccess && latest === null && (
            <EmptyState
              icon={<PlayCircle size={20} />}
              title="No reviews yet"
              line="Start a review from this page; the latest one is named here, and the rest are under Reviews."
              action={
                <Button variant="outline" size="sm" asChild>
                  <Link to="#start-h">Start a review</Link>
                </Button>
              }
            />
          )}
          {latest !== null && (
            <div className="space-y-2 px-4 py-3">
              {latest.ended_at !== null && <p className="text-xs text-fg-subtle">Finished {formatDate(latest.ended_at)}</p>}
              {latest.message !== "" && <p className="text-sm text-fg-muted">{latest.message}</p>}
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                <Link
                  to={`/projects/${projectId}/scans/${latest.scan_id}`}
                  aria-label={`Open review ${latest.scan_id}`}
                  className="inline-flex items-center gap-1 font-medium text-fg hover:underline"
                >
                  Open the review <ChevronRight size={14} aria-hidden="true" />
                </Link>
                {(scans.data?.items.length ?? 0) > 1 && (
                  <Link to={`/projects/${projectId}/reviews`} className="text-fg-muted hover:text-fg">
                    All {scans.data?.items.length} reviews
                  </Link>
                )}
              </div>
            </div>
          )}
        </section>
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
        </>
      }>
      {/* One panel, because it is one job: the file and the review of it. Two panels said the same thing twice and made
          the reader choose between them. */}
      <section aria-labelledby="start-h" className="tx-panel">
        <div className="border-b border-border px-5 py-4">
          <h2 id="start-h" tabIndex={-1} className="flex items-center gap-2 text-base font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent">
            <PlayCircle size={16} aria-hidden="true" className="text-fg-subtle" /> Upload and start a review
          </h2>
          <p className="mt-1 text-xs text-fg-muted">The latest upload of the source you pick.</p>
        </div>

        <div className="px-5 py-4">
          <UploadPanel projectId={projectId} embedded />
        </div>

        <div className="border-t border-border px-5 py-4">
          <h3 className="text-sm font-semibold">Review settings</h3>

          {artifacts.isPending && <LoadingBlock label="Loading the uploads…" rows={2} className="py-3" />}
          {artifacts.isError && <p role="alert" className="py-3 text-sm text-danger">{describeError(artifacts.error)}</p>}
          {artifacts.isSuccess && sources.size === 0 && (
            <p className="pt-3 text-sm text-fg-muted">Nothing uploaded yet.</p>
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
                onChange={setModelConnectionId}
                disabled={startScan.isPending || sourceId === null}
              />

              {/* What this review will do, said once, so nothing about it is a surprise after it starts. */}
              <ul className="space-y-1 rounded-lg bg-surface-raised p-3 text-xs text-fg-muted">
                <li>{modelLine}</li>
                <li>{rankingLine}</li>
              </ul>

              {sourceId !== null && (
                <div>
                  <Button
                    variant="strong"
                    disabled={startScan.isPending}
                    onClick={() => {
                      startScan.mutate(
                        { asset_id: sourceId, model_connection_id: modelConnectionId },
                        { onSuccess: (r) => navigate(`/projects/${projectId}/scans/${r.scan_id}`) },
                      );
                    }}
                  >
                    <PlayCircle size={14} aria-hidden="true" /> {startScan.isPending ? "Starting…" : "Start review"}
                  </Button>
                </div>
              )}
              {startScan.isError && <p role="alert" className="text-xs text-danger">{describeError(startScan.error)}</p>}
            </div>
          )}
        </div>
      </section>

      {/* The declarations matter to ranking, not to starting a review, so they sit under it, closed, with the count
          on the summary line: a reader who has never declared anything is not asked about it twice. */}
      <details className="tx-panel mt-4">
        <summary className="cursor-pointer px-5 py-3 text-sm font-semibold">
          Asset exposure and criticality{assets.isSuccess && assets.data.items.length > 0 ? ` (${assets.data.items.length})` : ""}
        </summary>
        <div className="border-t border-border">
          <AssetDeclarations projectId={projectId} embedded />
        </div>
      </details>
      </Workspace>

    </section>
  );
}
