// Owner 2, B2: project workspace - upload, artifacts, scans (TRX-03, TRX-05).
import { ArrowRight, ChevronRight, FolderGit2, Pencil, PlayCircle, ScrollText } from "lucide-react";
import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError } from "../api/client";
import { Badge, type BadgeTone } from "../components/ui/badge";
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
import { Workspace } from "../layouts/Workspace";
import { ProjectLifecycle } from "../features/projects/ProjectLifecycle";
import { restoreWindowFor } from "../features/projects/restore-window";
import { RenameProjectDialog } from "../features/projects/RenameProjectDialog";

const selectClass =
  "block h-9 w-full rounded-md border border-border-control bg-surface px-2 text-sm text-fg focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-50";

/** The words the ranking context uses when the owner has not said: unknown is an answer, not a blank. */
const contextWord = (value: string | undefined) => {
  const word = value ?? "unknown";
  return word === "unknown" ? "Unknown" : word.charAt(0).toUpperCase() + word.slice(1);
};

const runTone: Record<string, BadgeTone> = {
  completed: "ok",
  partial: "warn",
  failed: "danger",
  cancelled: "neutral",
  running: "info",
  queued: "neutral",
};

export function ProjectOverviewPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const artifacts = useArtifacts(projectId);
  const scans = useScans(projectId);
  const startScan = useCreateScan(projectId);
  const assets = useAssets(projectId);
  const sharing = useCodeSharing();
  const [chosenAssetId, setChosenAssetId] = useState<string | null>(null);
  // Which connection the next scan may use; null keeps it the deterministic-only scan (ADR-037).
  const [modelConnectionId, setModelConnectionId] = useState<string | null>(null);
  const [renaming, setRenaming] = useState(false);
  // A deleted project stops being readable, so the restore window is what the delete noted, not something this page can
  // read back: the 404 below is what says the project is in its window.
  const deletion = restoreWindowFor(projectId);
  // A rename closes the dialog, so focus lands on the heading that now carries the new name.
  const headingRef = useRef<HTMLHeadingElement>(null);

  if (project.isPending) return <p role="status">Loading…</p>;
  // Only a delete made in this tab opens this screen: a project that was never readable is not one being deleted.
  if (project.error instanceof ApiError && project.error.status === 404 && deletion !== null) {
    const name = deletion.name === "" ? "This project" : deletion.name;
    return (
      <section aria-labelledby="overview-h">
        <h1 id="overview-h" className="text-2xl font-semibold tracking-tight">{name}</h1>
        <p className="mt-1 text-xs text-fg-subtle">Nothing under it is readable while it is deleted. Restoring it, while the window is open, brings it all back.</p>
        <div className="mt-6">
          <ProjectLifecycle projectId={projectId} state="deleting" name={name} />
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
  const sources = new Map<string, string>();
  for (const artifact of artifacts.data?.items ?? []) {
    if (!sources.has(artifact.asset_id)) sources.set(artifact.asset_id, artifact.digest);
  }
  const sourceId = chosenAssetId !== null && sources.has(chosenAssetId) ? chosenAssetId : (sources.keys().next().value ?? null);
  const assetsById = new Map((assets.data?.items ?? []).map((asset) => [asset.id, asset]));
  const declared = sourceId !== null ? assetsById.get(sourceId) : undefined;
  // What the review will do, in the words the review itself uses, before anything is started.
  const modeLine =
    modelConnectionId === null
      ? "Deterministic checks only: no source goes to a model."
      : "Deterministic checks, then model tasks on the connection you picked.";
  const sharingLine = sharing.isPending
    ? "Reading this account's code sharing setting…"
    : sharing.isError
      ? "This account's code sharing setting could not be read."
      : sharing.data.share_code_with_models
        ? "Code sharing is on for this account."
        : "Code sharing is off for this account, so no source goes to a model.";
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
        titleRef={headingRef}
        titleTabIndex={-1}
        meta={
          <>
            {/* An active project is the normal case, so it says nothing; a project on its way out has to say so. */}
            {p.state !== "active" && <Badge tone="warn">{p.state}</Badge>}
            <span>Created {formatDate(p.created_at)}</span>
          </>
        }
        actions={
          <>
            <Button variant="outline" size="sm" onClick={() => setRenaming(true)}>
              <Pencil size={14} aria-hidden="true" /> Rename
            </Button>
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/intake`}>
                <FolderGit2 size={14} aria-hidden="true" /> Import from GitHub
              </Link>
            </Button>
            {latest && (
              <Button variant="outline" size="sm" asChild>
                <Link to={`/projects/${projectId}/scans/${latest.scan_id}`}>
                  Latest scan <ArrowRight size={14} aria-hidden="true" />
                </Link>
              </Button>
            )}
          </>
        }
      />

      <ProjectTabs projectId={projectId} />

      <Workspace rail={
        <section aria-labelledby="scans-h" className="tx-panel">
          <h2 id="scans-h" className="border-b border-border px-4 py-3 text-sm font-semibold">Scans</h2>
          {scans.isPending && <p role="status" className="px-4 py-3 text-sm text-fg-muted">Loading…</p>}
          {scans.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(scans.error)}</p>}
          {scans.isSuccess && scans.data.items.length === 0 && (
            <p className="px-4 py-4 text-sm text-fg-muted">No scans yet.</p>
          )}
          {scans.isSuccess && scans.data.items.length > 0 && (
            <ul className="divide-y divide-border">
              {scans.data.items.map((s) => (
                <li key={s.scan_id}>
                  <Link to={`/projects/${projectId}/scans/${s.scan_id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-surface-hover">
                    <ScrollText size={16} aria-hidden="true" className="text-fg-subtle" />
                    <span className="min-w-0 flex-1">
                      {/* A review is named by when it ran, not by its id: the id is in the address this row opens. */}
                      <span className="block text-xs text-fg">
                        {s.ended_at !== null ? `Review of ${formatDate(s.ended_at)}` : "Review in progress"}
                      </span>
                      <span className="mt-0.5 block truncate text-xs text-fg-subtle">{s.message}</span>
                    </span>
                    <Badge tone={runTone[s.state] ?? "neutral"}>{s.state}</Badge>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </section>
      }>
      {/* One panel, because it is one job: the file and the review of it. Two panels said the same thing twice and made
          the reader choose between them. */}
      <section aria-labelledby="start-h" className="tx-panel">
        <div className="border-b border-border px-5 py-4">
          <h2 id="start-h" className="flex items-center gap-2 text-base font-semibold">
            <PlayCircle size={16} aria-hidden="true" className="text-accent" /> Upload and start a review
          </h2>
          <p className="mt-1 text-xs text-fg-muted">The review uses the latest upload for the selected source when analysis starts.</p>
        </div>

        <div className="px-5 py-4">
          <UploadPanel projectId={projectId} embedded />
        </div>

        <div className="border-t border-border px-5 py-4">
          <h3 className="text-sm font-semibold">2. Start the review</h3>

          {artifacts.isPending && <p role="status" className="py-3 text-sm text-fg-muted">Loading…</p>}
          {artifacts.isError && <p role="alert" className="py-3 text-sm text-danger">{describeError(artifacts.error)}</p>}
          {artifacts.isSuccess && sources.size === 0 && (
            <p className="pt-3 text-sm text-fg-muted">Nothing uploaded yet. Upload a ZIP archive above to start a review.</p>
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

              {/* One statement of what this review will do, so nothing about it is a surprise after it starts. */}
              <ul className="space-y-1 rounded-lg bg-surface-raised p-3 text-xs text-fg-muted">
                <li>{modeLine}</li>
                <li>{sharingLine}</li>
                <li>{rankingLine}</li>
              </ul>

              {sourceId !== null && (
                <div>
                  <Button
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

      <div className="mt-6">
        <ProjectLifecycle projectId={projectId} state={p.state} name={p.name} />
      </div>

      <RenameProjectDialog
        projectId={projectId}
        currentName={p.name}
        open={renaming}
        onOpenChange={setRenaming}
        onRenamed={() => headingRef.current?.focus()}
      />
    </section>
  );
}
