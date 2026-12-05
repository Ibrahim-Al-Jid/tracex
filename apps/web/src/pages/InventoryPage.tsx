// Owner 2, M6: what a review actually read out of one artifact version, file by file, with the two states that look
// alike and are not: a version no review has read yet, and a review that read it and could index nothing.
import { ChevronRight, FileSearch } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { useProject } from "../features/projects/hooks";
import { useArtifacts, useInventory } from "../features/uploads/hooks";
import { deriveCheckCoverage, exclusionReasonText, readEligibleCapabilities, readExclusions } from "../features/uploads/inventory-extras";
import { formatDate } from "../lib/date";
import { describeError } from "../lib/errors";

export function InventoryPage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const artifacts = useArtifacts(projectId);
  const [params, setParams] = useSearchParams();
  const chosen = params.get("artifact") ?? "";
  const versions = artifacts.data?.items ?? [];
  // Without a choice the newest version is read, which is the one a reader almost always means.
  const versionId = chosen !== "" ? chosen : (versions[0]?.artifact_version_id ?? "");
  const inventory = useInventory(projectId, versionId);

  const files = inventory.data?.pages.flatMap((p) => p.items) ?? [];
  // Both ride on the inventory answer and are absent on an answer that predates them, so an absent list is nothing to
  // say rather than an error.
  const exclusions = readExclusions(inventory.data?.pages[0]);
  // The same answer the other way round: which files each check covers. Derived from the per-file lists, never asked for.
  const checks = deriveCheckCoverage(files);
  const snapshot = inventory.data?.pages[0]?.snapshot ?? null;
  const choose = (id: string) => {
    const next = new URLSearchParams(params);
    next.set("artifact", id);
    setParams(next, { replace: true });
  };

  return (
    <section aria-labelledby="inventory-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Inventory</span>
      </nav>

      <div className="mt-2">
        <h1 id="inventory-h" className="text-2xl font-semibold tracking-tight">Inventory</h1>
        <p className="mt-1 text-xs text-fg-subtle">What a review read out of one uploaded snapshot.</p>
      </div>

      <ProjectTabs projectId={projectId} />

      {artifacts.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading snapshots…</p>}
      {artifacts.isError && <p role="alert" className="mt-4 text-sm text-danger">{describeError(artifacts.error)}</p>}

      {artifacts.isSuccess && versions.length === 0 && (
        <div className="mt-4 rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
          <FileSearch size={22} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">No snapshots yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">Upload an archive on the project overview; its inventory appears here once a review reads it.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      {versions.length > 0 && (
        <>
          <div className="mt-4 flex flex-wrap items-end gap-3">
            <label htmlFor="inventory-version" className="text-xs text-fg-subtle">
              <span className="mb-1 block">Snapshot</span>
              <select
                id="inventory-version"
                className="min-h-6 rounded-md border border-border bg-surface px-2 text-xs text-fg"
                value={versionId}
                onChange={(e) => choose(e.target.value)}
              >
                {versions.map((v) => (
                  <option key={v.artifact_version_id} value={v.artifact_version_id}>
                    {v.kind} · {formatDate(v.created_at)} · {v.digest.slice(0, 12)}…
                  </option>
                ))}
              </select>
            </label>
            {snapshot !== null && (
              <p className="text-xs text-fg-subtle">
                {/* One page of files at a time and no total from the API, so this counts the files loaded. */}
                Read {formatDate(snapshot.created_at)} · {files.length} {files.length === 1 ? "file" : "files"} indexed
                {inventory.hasNextPage ? " so far" : ""}
              </p>
            )}
          </div>

          {inventory.isPending && <p role="status" className="mt-4 text-sm text-fg-muted">Loading inventory…</p>}
          {inventory.isError && (
            <div role="alert" className="mt-4 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
              <p>{describeError(inventory.error)}</p>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => void inventory.refetch()}>Try again</Button>
            </div>
          )}

          {inventory.isSuccess && snapshot === null && (
            <p className="mt-4 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
              No review has read this snapshot yet, so there is nothing indexed to show.
            </p>
          )}

          {inventory.isSuccess && snapshot !== null && files.length === 0 && (
            <p className="mt-4 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
              A review read this snapshot and found no file it could index.
            </p>
          )}

          {files.length > 0 && (
            <ul className="mt-4 divide-y divide-border rounded-lg border border-border bg-surface">
              {files.map((f) => {
                const eligible = readEligibleCapabilities(f);
                return (
                <li key={`${f.path}-${f.digest}`} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                  <span className="w-full min-w-0 sm:w-auto sm:flex-1">
                    {/* The path takes its own line at a phone width, and only the path breaks anywhere it has to. */}
                    <span className="block break-all font-mono text-xs text-fg-muted">{f.path}</span>
                    {/* The checks this file was eligible for, as the API sends them: check ids, no state or reason. Kept
                        out of the path's break-anywhere span, so a long id breaks at its hyphens instead of mid-word. */}
                    {eligible.length > 0 && (
                      <span className="mt-0.5 block break-words text-[0.6875rem] text-fg-subtle">
                        Eligible for {eligible.join(", ")}
                      </span>
                    )}
                  </span>
                  <span className="font-mono text-[0.6875rem] text-fg-subtle" title={f.digest}>{f.digest.slice(0, 12)}…</span>
                  {f.language !== null && <Badge tone="neutral">{f.language}</Badge>}
                  <Badge tone={f.parse_state === "parsed" ? "ok" : f.parse_state === "failed" ? "danger" : "neutral"}>{f.parse_state}</Badge>
                </li>
                );
              })}
            </ul>
          )}

          {inventory.hasNextPage && (
            <Button variant="outline" size="sm" className="mt-4" disabled={inventory.isFetchingNextPage} onClick={() => void inventory.fetchNextPage()}>
              {inventory.isFetchingNextPage ? "Loading…" : "Load more files"}
            </Button>
          )}

          {exclusions.length > 0 && (
            <section aria-labelledby="exclusions-h" className="mt-4 rounded-lg border border-border bg-surface">
              <h2 id="exclusions-h" className="border-b border-border px-4 py-3 text-sm font-semibold">What this review left out</h2>
              <ul className="divide-y divide-border">
                {exclusions.map((e) => (
                  <li key={e.path} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                    <span className="w-full min-w-0 font-mono text-xs break-all text-fg-muted sm:w-auto sm:flex-1">{e.path}</span>
                    <span className="text-[0.6875rem] text-fg-subtle">{exclusionReasonText(e.reason)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {checks.length > 0 && (
            <section aria-labelledby="checks-h" className="mt-4 rounded-lg border border-border bg-surface">
              <h2 id="checks-h" className="border-b border-border px-4 py-3 text-sm font-semibold">Checks and the files they cover</h2>
              {/* Derived from the files loaded so far, so an open page means a check can be missing from this section. */}
              {inventory.hasNextPage && (
                <p className="border-b border-border px-4 py-2 text-[0.6875rem] text-fg-subtle">
                  Built from the files loaded so far; a check whose files are on a later page appears once they are loaded.
                </p>
              )}
              <ul className="divide-y divide-border">
                {checks.map((c) => (
                  <li key={c.checkId} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
                    <span className="w-full min-w-0 font-mono text-xs break-words text-fg-muted sm:w-auto sm:flex-1">{c.checkId}</span>
                    <span className="w-full min-w-0 text-[0.6875rem] break-all text-fg-subtle sm:w-auto">
                      {c.paths.length === 0 ? "no file listed" : c.paths.join(", ")}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}

        </>
      )}
    </section>
  );
}
