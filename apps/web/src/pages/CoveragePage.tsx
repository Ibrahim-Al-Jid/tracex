// Owner 2, M6 (proposal item 2): what one review covered and the files it read, on one screen. The review is named in
// the address and its source version comes from the report itself, so the screen cannot drift onto another snapshot
// while a reader is looking at it: there is no snapshot picker here, only the review's own source.
import { AlertTriangle, ChevronRight, FileSearch } from "lucide-react";
import { Link, useParams } from "react-router";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { ProjectTabs } from "../features/projects/ProjectTabs";
import { useProject } from "../features/projects/hooks";
import { useInventory } from "../features/uploads/hooks";
import { deriveCheckCoverage, exclusionReasonText, readEligibleCapabilities, readExclusions } from "../features/uploads/inventory-extras";
import { ReviewSelector, useSelectedReview } from "../features/findings/ReviewSelector";
import { useReport } from "../features/reports/hooks";
import { coverageSentence } from "../features/reviews/coverage-summary";
import { checkLabel } from "../features/reviews/rule-names";
import { describeError } from "../lib/errors";

const stateTone: Record<string, BadgeTone> = {
  executed: "ok",
  skipped: "warn",
  failed: "danger",
  unsupported: "neutral",
  not_applicable: "neutral",
  budget_limited: "warn",
};

export function CoveragePage() {
  const { projectId = "" } = useParams();
  const project = useProject(projectId);
  const { scans, items, scanId, choose } = useSelectedReview(projectId);
  const report = useReport(projectId, scanId);
  // Pinned: the version the review says it read, never the newest upload. A report that predates the field has no
  // version, and then this screen says so instead of showing a different snapshot's files.
  const versionId = report.data?.artifact_version_id ?? "";
  const inventory = useInventory(projectId, versionId);
  const files = inventory.data?.pages.flatMap((p) => p.items) ?? [];
  const exclusions = readExclusions(inventory.data?.pages[0]);
  const checks = deriveCheckCoverage(files);
  const records = report.data?.coverage.records ?? [];

  return (
    <section aria-labelledby="coverage-page-h">
      <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-xs text-fg-subtle">
        <Link to="/projects" className="inline-flex min-h-6 items-center hover:text-fg-muted">Projects</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <Link to={`/projects/${projectId}/overview`} className="inline-flex min-h-6 items-center hover:text-fg-muted">{project.data?.name ?? "Project"}</Link>
        <ChevronRight size={12} aria-hidden="true" />
        <span aria-current="page" className="text-fg-muted">Coverage and files</span>
      </nav>

      <div className="tx-page-header flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 id="coverage-page-h" className="font-semibold tracking-tight">Coverage and files</h1>
          <p className="mt-2 text-sm text-fg-muted">
            What one review checked, what it did not, and the files it read from the source it named.
          </p>
        </div>
        {items.length > 0 && <ReviewSelector scans={items} value={scanId} onChange={choose} />}
      </div>

      <ProjectTabs projectId={projectId} />

      {scans.isPending && scanId === "" && <p role="status" className="mt-5 text-sm text-fg-muted">Loading reviews…</p>}
      {scans.isError && scanId === "" && (
        <p role="alert" className="tx-panel mt-5 p-4 text-sm text-danger">{describeError(scans.error)}</p>
      )}
      {scans.isSuccess && items.length === 0 && scanId === "" && (
        <div className="mt-6 rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
          <FileSearch size={22} aria-hidden="true" className="mx-auto text-fg-subtle" />
          <p className="mt-3 text-sm font-medium">This project has no reviews yet</p>
          <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">Coverage is recorded by the review that ran the checks.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link to={`/projects/${projectId}/overview`}>Go to the project overview</Link>
          </Button>
        </div>
      )}

      {scanId !== "" && report.isPending && <p role="status" className="mt-6 text-sm text-fg-muted">Loading this review's coverage…</p>}
      {report.isError && (
        <div role="alert" className="mt-6 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
          <p>{describeError(report.error)}</p>
          <Button variant="outline" size="sm" className="mt-3" onClick={() => void report.refetch()}>Try again</Button>
        </div>
      )}

      {report.isSuccess && (
        <>
          {/* A partial run says so here in the same words the results screen uses, so the two screens agree. */}
          {report.data.partial && (
            <div className="mt-6 flex gap-2 rounded-lg border border-warn/40 bg-warn-soft p-3 text-xs text-warn">
              <AlertTriangle size={15} aria-hidden="true" className="mt-0.5 shrink-0" />
              <p>This run is partial: at least one registered check did not run. The limitations in the summary say which.</p>
            </div>
          )}

          {/* What ran and what did not, first: a list of files answers a different question from this one. */}
          <div className="tx-panel mt-5 p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm font-medium">{coverageSentence(records)}</p>
              <Button asChild variant="outline" size="sm">
                <Link to={`/projects/${projectId}/reviews/${scanId}`}>Open review results</Link>
              </Button>
            </div>
            {report.data.limitations.length > 0 && (
              <ul aria-label="Limitations of this review" className="mt-2 list-disc space-y-1 pl-5 text-xs text-fg-muted">
                {report.data.limitations.map((l) => <li key={l}>{l}</li>)}
              </ul>
            )}
          </div>

          <h2 id="checks-h" className="mt-6 text-base font-semibold">Checks</h2>
          {records.length === 0 ? (
            <p className="mt-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
              This review recorded no check outcomes, so nothing here says a check ran.
            </p>
          ) : (
            <div role="region" aria-labelledby="checks-h" tabIndex={0} className="tx-panel mt-2 overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent">
              <table className="tx-data-table w-full text-left text-xs">
                <caption className="sr-only">Every registered check and whether it ran</caption>
                <thead className="border-b border-border text-fg-subtle">
                  <tr>
                    <th scope="col" className="px-3 py-2 font-medium">Check</th>
                    <th scope="col" className="px-3 py-2 font-medium">State</th>
                    <th scope="col" className="px-3 py-2 font-medium">Eligible</th>
                    <th scope="col" className="px-3 py-2 font-medium">Reviewed</th>
                    <th scope="col" className="px-3 py-2 font-medium">Why</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {records.map((c) => (
                    <tr key={c.check_id}>
                      <td className="px-3 py-2 text-fg">
                        {/* The check's name, with its id beside it as the expert's handle on the same row. */}
                        {checkLabel(c.check_id)}
                        <span className="ml-2 font-mono text-[0.6875rem] text-fg-subtle">{c.check_id}</span>
                      </td>
                      <td className="px-3 py-2"><Badge tone={stateTone[c.state] ?? "neutral"}>{c.state}</Badge></td>
                      <td className="px-3 py-2 text-fg-muted">{c.eligible_count}</td>
                      <td className="px-3 py-2 text-fg-muted">{c.reviewed_count}</td>
                      <td className="px-3 py-2 text-fg-subtle">{c.reason ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {report.data.not_applicable.length > 0 && (
            <>
              <h2 id="na-h" className="mt-6 text-sm font-semibold">Nothing to check</h2>
              <p className="mt-1 text-xs text-fg-subtle">Checks that had nothing to look at in this source. They are not failures.</p>
              <ul aria-labelledby="na-h" className="mt-2 space-y-1 text-xs text-fg-muted">
                {report.data.not_applicable.map((n) => (
                  <li key={n.check_id}>
                    <span className="text-fg">{checkLabel(n.check_id)}</span>: {n.reason ?? "no reason recorded"}{" "}
                    <span className="font-mono text-[0.6875rem] text-fg-subtle">{n.check_id}</span>
                  </li>
                ))}
              </ul>
            </>
          )}

          <h2 id="files-h" className="mt-6 text-base font-semibold">Files this review read</h2>
          <p className="mt-1 text-xs text-fg-subtle">
            {report.data.artifact_version_id ? (
              <>
                {/* One page of files at a time and no total from the API, so this counts the files loaded. */}
                Snapshot digest <span className="font-mono">{report.data.snapshot_digest.slice(0, 12)}…</span> · {files.length}{" "}
                {files.length === 1 ? "file" : "files"} indexed{inventory.hasNextPage ? " so far" : ""}
              </>
            ) : (
              "This report did not record which source version it read, so no file list is shown rather than a guess."
            )}
          </p>

          {versionId !== "" && inventory.isPending && <p role="status" className="mt-2 text-sm text-fg-muted">Loading files…</p>}
          {inventory.isError && (
            <div role="alert" className="mt-2 rounded-lg border border-danger/40 bg-danger-soft p-3 text-sm text-danger">
              <p>{describeError(inventory.error)}</p>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => void inventory.refetch()}>Try again</Button>
            </div>
          )}
          {versionId !== "" && inventory.isSuccess && files.length === 0 && (
            <p className="mt-2 rounded-lg border border-border bg-surface p-4 text-sm text-fg-muted">
              The review read this source and found no file it could index.
            </p>
          )}

          {files.length > 0 && (
            <ul className="tx-panel mt-2 p-1">
              {files.map((f) => {
                const eligible = readEligibleCapabilities(f);
                return (
                  <li key={`${f.path}-${f.digest}`} className="tx-project-row flex flex-wrap items-center gap-3 rounded-lg px-4 py-2.5">
                    <span className="w-full min-w-0 sm:w-auto sm:flex-1">
                      <span className="block break-all font-mono text-xs text-fg-muted">{f.path}</span>
                      {/* Eligibility is a candidate list, not an outcome: the check's own state above says whether it
                          ran. The names are the checks' names, with the ids kept as the expert's handle. */}
                      {eligible.length > 0 && (
                        <span className="mt-0.5 block break-words text-[0.6875rem] text-fg-subtle">
                          Eligible for {eligible.map((id) => checkLabel(id)).join(", ")}. Eligibility is not a result: the
                          check&apos;s state above says whether it ran.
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
            <section aria-labelledby="exclusions-h" className="tx-panel mt-6">
              <h2 id="exclusions-h" className="border-b border-border px-4 py-3 text-sm font-semibold">What this review left out</h2>
              <ul className="divide-y divide-border">
                {exclusions.map((e) => (
                  <li key={`${e.path}:${e.reason}`} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
                    <span className="w-full min-w-0 font-mono text-xs break-all text-fg-muted sm:w-auto sm:flex-1">{e.path}</span>
                    <span className="text-[0.6875rem] text-fg-subtle">{exclusionReasonText(e.reason)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {checks.length > 0 && (
            <section aria-labelledby="check-files-h" className="tx-panel mt-6">
              <h2 id="check-files-h" className="border-b border-border px-4 py-3 text-sm font-semibold">Which files each check could read</h2>
              <p className="border-b border-border px-4 py-2 text-[0.6875rem] text-fg-subtle">
                Built from the files loaded so far; a check whose files are on a later page appears once they are loaded.
                A file listed here was a candidate for that check, not a file it ran on.
              </p>
              <ul className="divide-y divide-border">
                {checks.map((c) => (
                  <li key={c.checkId} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
                    <span className="w-full min-w-0 text-xs break-words text-fg-muted sm:w-auto sm:flex-1">
                      {checkLabel(c.checkId)}
                      <span className="ml-2 font-mono text-[0.6875rem] text-fg-subtle">{c.checkId}</span>
                    </span>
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
