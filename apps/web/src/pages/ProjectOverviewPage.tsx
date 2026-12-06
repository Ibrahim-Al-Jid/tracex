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
import { useArtifacts } from "../features/uploads/hooks";
import { AssetDeclarations } from "../features/uploads/AssetDeclarations";
import { UploadPanel } from "../features/uploads/UploadPanel";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";
import { formatBytes } from "../lib/upload-validation";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { ProjectLifecycle } from "../features/projects/ProjectLifecycle";
import { restoreWindowFor } from "../features/projects/restore-window";
import { RenameProjectDialog } from "../features/projects/RenameProjectDialog";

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

  return (
    <section aria-labelledby="overview-h">
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">{p.name}</span>
      </nav>

      <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="overview-h" ref={headingRef} tabIndex={-1} className="text-2xl font-semibold tracking-tight">{p.name}</h1>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-fg-subtle">
            <Badge tone={p.state === "active" ? "ok" : "warn"}>{p.state}</Badge>
            <span>Created {formatDate(p.created_at)}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setRenaming(true)}>
            <Pencil size={13} aria-hidden="true" /> Rename
          </Button>
          <Button variant="outline" size="sm" asChild>
            <Link to={`/projects/${projectId}/intake`}>
              <FolderGit2 size={13} aria-hidden="true" /> Import from GitHub
            </Link>
          </Button>
          {latest && (
            <Button variant="outline" size="sm" asChild>
              <Link to={`/projects/${projectId}/scans/${latest.scan_id}`}>
                Latest scan <ArrowRight size={13} aria-hidden="true" />
              </Link>
            </Button>
          )}
        </div>
      </div>

      <ProjectTabs projectId={projectId} />

      <div className="mt-6 space-y-4">
        <UploadPanel projectId={projectId} />
        <AssetDeclarations projectId={projectId} />

        <section aria-labelledby="artifacts-h" className="rounded-lg border border-border bg-surface">
          <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border px-4 py-3">
            <div className="min-w-0">
              <h2 id="artifacts-h" className="text-sm font-semibold">Uploaded snapshots</h2>
              <p className="mt-0.5 text-xs text-fg-subtle">A scan reads one snapshot. Model analysis is opt-in and pinned to the connection you pick.</p>
            </div>
            <ModelConnectionPicker value={modelConnectionId} onChange={setModelConnectionId} disabled={startScan.isPending} />
          </div>
          {artifacts.isPending && <p role="status" className="px-4 py-3 text-sm text-fg-muted">Loading…</p>}
          {artifacts.isError && <p role="alert" className="px-4 py-3 text-sm text-danger">{describeError(artifacts.error)}</p>}
          {artifacts.isSuccess && artifacts.data.items.length === 0 && (
            <p className="px-4 py-4 text-sm text-fg-muted">Nothing uploaded yet. Upload a ZIP archive to start a review.</p>
          )}
          {artifacts.isSuccess && artifacts.data.items.length > 0 && (
            <ul className="divide-y divide-border">
              {artifacts.data.items.map((a) => (
                <li key={a.artifact_version_id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-mono text-xs text-fg">{a.digest.slice(0, 16)}…</span>
                    <span className="mt-0.5 block text-xs text-fg-subtle">{formatBytes(a.size_bytes)} · {formatDate(a.created_at)}</span>
                  </span>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={startScan.isPending}
                    onClick={() => {
                      startScan.mutate({ asset_id: a.asset_id, model_connection_id: modelConnectionId }, { onSuccess: (r) => navigate(`/projects/${projectId}/scans/${r.scan_id}`) });
                    }}
                  >
                    <PlayCircle size={13} aria-hidden="true" /> Start scan
                  </Button>
                </li>
              ))}
            </ul>
          )}
          {startScan.isError && <p role="alert" className="px-4 py-2 text-xs text-danger">{describeError(startScan.error)}</p>}
        </section>

        <section aria-labelledby="scans-h" className="rounded-lg border border-border bg-surface">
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
                    <ScrollText size={15} aria-hidden="true" className="text-fg-subtle" />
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
      </div>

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
